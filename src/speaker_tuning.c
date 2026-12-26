/*
 * speaker_tuning - laptop sound processor (LADSPA), 7.1 in, stereo out.
 *
 *   virtual surround -> dialogue -> leveler, adaptive EQ, user EQ, loudness
 *     -> speaker EQ, 3-group compressor, 20-band regulator (internal
 *        speakers only)
 *     -> look-ahead peak limiter
 *
 * Everything before the limiter is computed per STFT frame and applied once,
 * so the stages add no phase distortion between bands. This is an independent
 * implementation driven by a DAX3-style tuning; it contains no Dolby code.
 */
#include <complex.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "ladspa_abi.h"

#define N 1024            /* STFT size: 46.9 Hz bins at 48 kHz */
#define HOP (N / 4)
#define HALF (N / 2)
#define BANDS 20
#define GROUPS 3
#define LOOKAHEAD 240     /* limiter, 5 ms at 48 kHz */

#define REG_KNEE_DB 24.0f /* threshold_low is 12 dB below threshold_high */
#define MBC_KNEE_DB 6.0f
#define IEQ_RANGE_DB 6.0f
#define IEQ_GATE_DB -60.0f
#define IEQ_FLOOR_DB 40.0f /* bands this far below the loudest get no boost */
#define TIMBRE 0.75f      /* regulator-timbre-preservation 12/16 */

#define PAIRS 4           /* front, centre+LFE, rear, side */
#define HEAD_RADIUS 0.0875f
#define SOUND_SPEED 343.0f
#define FRONT_ANGLE 30.0f /* ITU-R BS.775 layout */
#define SIDE_ANGLE 110.0f
#define REAR_ANGLE 145.0f
#define EXTERNAL_ANGLE 15.0f /* a TV or monitor at its usual distance */
#define DOWNMIX 0.7071f
#define SIDE_GAIN_MAX 2.5f /* 8 dB: bounds the ill-conditioned low end */
#define DIALOG_RANGE_DB 9.0f
#define LEVEL_GATE -60.0f
#define LOUD_ATTEN_MAX 30.0f

enum { OUT_INTERNAL, OUT_HEADPHONES, OUT_EXTERNAL };

enum {
    P_IN, /* FL FR FC LFE RL RR SL SR, PipeWire's 7.1 order */
    P_OUT_L = P_IN + 2 * PAIRS, P_OUT_R, P_LATENCY,
    P_ENABLED, P_OUTPUT,
    P_PREGAIN, P_CEILING, P_IEQ_AMOUNT, P_MBC_ON, P_REG_ON,
    P_SURROUND, P_SURROUND_BOOST, P_SPEAKER_ANGLE,
    P_DIALOG, P_LEVELER, P_LEVEL_TARGET, P_ATTENUATION,
    P_MB_TOP,
    P_MB_THR = P_MB_TOP + GROUPS,
    P_MB_SLOPE = P_MB_THR + GROUPS,
    P_FREQ = P_MB_SLOPE + GROUPS,
    P_EQ = P_FREQ + BANDS,
    P_IEQ = P_EQ + BANDS,
    P_USER = P_IEQ + BANDS,
    P_LOUD = P_USER + BANDS,
    P_THR = P_LOUD + BANDS,
    P_ISO = P_THR + BANDS,
    P_COUNT = P_ISO + BANDS
};

typedef struct {
    LADSPA_Data *port[P_COUNT];
    float rate;

    float window[N], cos_t[HALF], sin_t[HALF];
    unsigned rev[N];

    /* A pair of channels travels as the real and imaginary part of a signal. */
    float in[2 * PAIRS][N], ola_l[N], ola_r[N];
    unsigned idle[PAIRS];       /* samples since the pair last had signal */
    int sides;                  /* side pair in use: rear moves further back */
    unsigned pos, hop_count;

    float freq[BANDS];
    int bin_band[HALF + 1];     /* band that owns the energy of a bin */
    int bin_lo[HALF + 1];       /* interpolation segment and position */
    float bin_frac[HALF + 1];

    /* Virtualizer: gains for the mid and side of each pair, per bin. */
    float complex mid[PAIRS][HALF + 1], side[PAIRS][HALF + 1];
    float virt_key[5];
    float speech[BANDS], k_weight[BANDS];
    float dialog_gain[BANDS], level_gain;
    double loudness;
    int loudness_primed;

    double ieq_power[BANDS];
    int ieq_primed;
    float ieq_gain[BANDS], mbc_gain[GROUPS], reg_gain[BANDS];

    float dly_l[LOOKAHEAD], dly_r[LOOKAHEAD], box[LOOKAHEAD];
    float hold_val[LOOKAHEAD + 1];
    unsigned long hold_idx[LOOKAHEAD + 1];
    unsigned hold_head, hold_len;
    unsigned lim_pos;
    unsigned long lim_n;
    double box_sum;
    float lim_env, lim_release;
} Tuning;

static float from_db(float db) { return powf(10.0f, db / 20.0f); }
static float power_db(double p) { return 10.0f * log10f((float)p + 1e-12f); }
static float clampf(float x, float lo, float hi)
{
    return x < lo ? lo : (x > hi ? hi : x);
}
static float finite_or_zero(float x) { return isfinite(x) ? x : 0.0f; }

/* Gain reduction (>= 0 dB) of a soft-knee compressor; slope 0 is a limiter. */
static float reduction(float level, float thr, float slope, float knee)
{
    float over = level - thr;
    if (over <= -knee / 2)
        return 0.0f;
    if (over < knee / 2)
        over = (over + knee / 2) * (over + knee / 2) / (2 * knee);
    return (1.0f - slope) * over;
}

/* One-pole smoothing coefficient per STFT frame. */
static float frame_coef(const Tuning *t, float seconds)
{
    return 1.0f - expf(-(float)HOP / (t->rate * seconds));
}

static void fft(const Tuning *t, float *re, float *im)
{
    for (unsigned i = 0; i < N; i++) {
        unsigned j = t->rev[i];
        if (j > i) {
            float a = re[i], b = im[i];
            re[i] = re[j]; im[i] = im[j];
            re[j] = a; im[j] = b;
        }
    }
    for (unsigned len = 2; len <= N; len <<= 1) {
        unsigned half = len / 2, step = N / len;
        for (unsigned s = 0; s < N; s += len)
            for (unsigned k = 0; k < half; k++) {
                float wr = t->cos_t[k * step], wi = -t->sin_t[k * step];
                unsigned a = s + k, b = a + half;
                float xr = re[b] * wr - im[b] * wi;
                float xi = re[b] * wi + im[b] * wr;
                re[b] = re[a] - xr; im[b] = im[a] - xi;
                re[a] += xr; im[a] += xi;
            }
    }
}

/* Rebuild the bin maps when the band frequencies change. */
static void update_bands(Tuning *t)
{
    int changed = 0;
    for (int b = 0; b < BANDS; b++)
        if (t->freq[b] != *t->port[P_FREQ + b]) {
            t->freq[b] = *t->port[P_FREQ + b];
            changed = 1;
        }
    if (!changed)
        return;
    for (int k = 0; k <= HALF; k++) {
        float f = k * t->rate / N;
        int b = 0, lo = 0;
        while (b < BANDS - 1 && f > 0.5f * (t->freq[b] + t->freq[b + 1]))
            b++;
        while (lo < BANDS - 2 && f > t->freq[lo + 1])
            lo++;
        float span = t->freq[lo + 1] - t->freq[lo];
        t->bin_band[k] = b;
        t->bin_lo[k] = lo;
        t->bin_frac[k] =
            span > 0 ? clampf((f - t->freq[lo]) / span, 0, 1) : 0.0f;
    }
    for (int b = 0; b < BANDS; b++) {
        float f = fmaxf(t->freq[b], 1);
        /* Where speech intelligibility lives (ANSI S3.5): 1-4 kHz. */
        t->speech[b] = clampf(fminf(log2f(f / 250) / 2, log2f(8000 / f)), 0, 1);
        /* ITU-R BS.1770 K-weighting: +4 dB shelf and 38 Hz high-pass. */
        float hp = f * f / (f * f + 38 * 38), x = f * f / (1500.0f * 1500.0f);
        t->k_weight[b] = hp * hp * (1 + 2.512f * x * x) / (1 + x * x);
    }
}

/*
 * Response of a rigid spherical head for one ear (Brown & Duda, IEEE TSAP
 * 1998): one pole/one zero shadow plus Woodworth's delay. `incidence` is the
 * angle between the source and the axis of that ear, in degrees.
 */
static float complex head(float f, float incidence)
{
    float w = 2 * (float)M_PI * f, w0 = SOUND_SPEED / HEAD_RADIUS;
    float alpha = 1.05f + 0.95f * cosf(incidence * 1.2f * (float)M_PI / 180);
    float rad = incidence * (float)M_PI / 180;
    float delay = (incidence < 90 ? -cosf(rad) : rad - (float)M_PI / 2) / w0;
    float complex shadow = (1 + I * alpha * w / (2 * w0)) / (1 + I * w / (2 * w0));
    return shadow * cexpf(-I * w * delay);
}

/* Ear response to the mid (sum) and side (difference) of a pair at +-angle. */
static void pair_response(float f, float angle, float complex *sum,
                          float complex *diff)
{
    float near = fabsf(90 - angle);
    float far = angle <= 90 ? 90 + angle : 270 - angle;
    float complex hi = head(f, near), hc = head(f, far);
    *sum = hi + hc;
    *diff = hi - hc;
}

static float complex bounded(float complex g)
{
    float m = cabsf(g);
    return m > SIDE_GAIN_MAX ? g * (SIDE_GAIN_MAX / m) : g;
}

/*
 * Place each pair of channels around the listener. Everything is left/right
 * symmetric, so mid and side can be filtered independently (Cooper & Bauck's
 * shuffler). On headphones the ears are reached directly; on speakers the
 * path from speakers at +-spk degrees is divided out, which cancels crosstalk.
 * Gains are relative to the front mid, which therefore stays untouched:
 * voices keep their timbre and mono sources are not altered.
 */
static void update_virtualizer(Tuning *t, int headphones, float amount,
                               float boost_db, float spk)
{
    float key[5] = {headphones, amount, boost_db, spk, t->sides};
    if (t->mid[0][1] != 0 && !memcmp(key, t->virt_key, sizeof key))
        return;
    memcpy(t->virt_key, key, sizeof key);

    float surround = DOWNMIX * from_db(amount > 0 ? boost_db : 0);
    const float angle[PAIRS] = {FRONT_ANGLE, 0,
                                t->sides ? REAR_ANGLE : SIDE_ANGLE, SIDE_ANGLE};
    for (int k = 0; k <= HALF; k++) {
        float f = fmaxf(k * t->rate / N, 1), mix = amount;
        float complex ref, unused, s_spk, d_spk = 1;
        pair_response(f, FRONT_ANGLE, &ref, &unused);
        if (!headphones) {
            /* No cancellation where the speakers have no output to spare, and
             * less where small head movements would break it. */
            mix *= clampf(log2f(f / 150) / 1.4f, 0, 1)
                 * clampf(1 - 0.7f * log2f(f / 7000), 0.3f, 1);
            pair_response(f, spk, &s_spk, &d_spk);
            d_spk /= s_spk;
        }
        for (int p = 0; p < PAIRS; p++) {
            float base = p == 0 ? 1 : DOWNMIX;
            float level = p == 0 ? 1 : surround;
            float complex m = base, s = base;
            if (p != 1 && k > 0 && k < HALF) {
                float complex sum, diff;
                pair_response(f, angle[p], &sum, &diff);
                m += mix * (level * bounded(sum / ref) - base);
                s += mix * (level * bounded(diff / ref / d_spk) - base);
            }
            t->mid[p][k] = m;
            t->side[p][k] = s;
        }
    }
}

/* Raise speech while it dominates the centre of the image. */
static void update_dialog(Tuning *t, const float *centre, const float *sides,
                          float amount)
{
    float c = frame_coef(t, 0.1f);
    for (int b = 0; b < BANDS; b++) {
        float share = centre[b] / (centre[b] + sides[b] + 1e-9f);
        float goal = amount * DIALOG_RANGE_DB * t->speech[b]
                   * clampf((share - 0.5f) / 0.4f, 0, 1);
        t->dialog_gain[b] += c * (goal - t->dialog_gain[b]);
    }
}

/* Bring the short-term loudness (ITU-R BS.1770, 3 s) closer to a target. */
static void update_leveler(Tuning *t, const float *pl, const float *pr,
                           float amount, float target)
{
    double sum = 0;
    for (int b = 0; b < BANDS; b++)
        sum += t->k_weight[b] * 0.5 * (pl[b] + pr[b]);
    if (power_db(sum) > LEVEL_GATE) {
        /* Follow rises faster than falls, so pauses do not pump. */
        double c = frame_coef(t, sum > t->loudness ? 1.0f : 3.0f);
        t->loudness = t->loudness_primed ? t->loudness + c * (sum - t->loudness)
                                         : sum;
        t->loudness_primed = 1;
    }
    float goal = 0;
    if (t->loudness_primed && amount > 0)
        goal = clampf(amount * (target - (power_db(t->loudness) - 0.691f)), -12, 9);
    t->level_gain += frame_coef(t, goal < t->level_gain ? 0.3f : 2.0f)
                   * (goal - t->level_gain);
}

/*
 * Adaptive ("intelligent") EQ: nudge the long-term spectrum of the programme
 * towards a target. Only the shape matters, so the mean difference is removed.
 */
static void update_ieq(Tuning *t, const float *power, float amount)
{
    double total = 0;
    float level[BANDS], loudest = -200, mean = 0;
    int used = 0;

    for (int b = 0; b < BANDS; b++)
        total += power[b];
    if (amount > 0 && power_db(total) > IEQ_GATE_DB) {
        double c = frame_coef(t, 3.0f);
        for (int b = 0; b < BANDS; b++)
            t->ieq_power[b] = t->ieq_primed
                ? t->ieq_power[b] + c * (power[b] - t->ieq_power[b])
                : power[b];
        t->ieq_primed = 1;
    }
    for (int b = 0; b < BANDS; b++) {
        level[b] = power_db(t->ieq_power[b]);
        loudest = fmaxf(loudest, level[b]);
    }
    for (int b = 0; b < BANDS; b++)
        if (level[b] > loudest - IEQ_FLOOR_DB) {
            mean += *t->port[P_IEQ + b] - level[b];
            used++;
        }
    mean = used ? mean / used : 0;

    float c = frame_coef(t, 1.0f);
    for (int b = 0; b < BANDS; b++) {
        float goal = 0;
        if (t->ieq_primed && amount > 0) {
            goal = amount * (*t->port[P_IEQ + b] - level[b] - mean);
            goal = clampf(goal, -IEQ_RANGE_DB, IEQ_RANGE_DB);
            if (level[b] <= loudest - IEQ_FLOOR_DB)
                goal = fminf(goal, 0);  /* never lift noise */
        }
        t->ieq_gain[b] += c * (goal - t->ieq_gain[b]);
    }
}

/* Combine the stages into one gain (dB) per band; the regulator's own gain
 * stays in reg_gain because it is spread over the bins differently. */
static void compute_gains(Tuning *t, const float *power, float *gain,
                          int internal)
{
    /* The tuning describes the internal speakers; other outputs skip it. */
    float pre = internal ? *t->port[P_PREGAIN] : 0, level[BANDS];
    float atten = clampf(*t->port[P_ATTENUATION], 0, LOUD_ATTEN_MAX);

    update_ieq(t, power, *t->port[P_IEQ_AMOUNT]);
    for (int b = 0; b < BANDS; b++) {
        gain[b] = pre + t->level_gain + t->ieq_gain[b] + *t->port[P_USER + b]
                + atten * *t->port[P_LOUD + b];
        if (internal)
            gain[b] += *t->port[P_EQ + b];
        level[b] = power_db(power[b]) + gain[b];
    }

    int b = 0;
    for (int g = 0; g < GROUPS; g++) {
        int first = b, top = (int)*t->port[P_MB_TOP + g];
        double sum = 0;
        for (; b < top && b < BANDS; b++)
            sum += pow(10.0, level[b] / 10.0);
        float goal = 0;
        if (internal && *t->port[P_MBC_ON] > 0.5f)
            goal = -reduction(power_db(sum), *t->port[P_MB_THR + g],
                              *t->port[P_MB_SLOPE + g], MBC_KNEE_DB);
        t->mbc_gain[g] += frame_coef(t, goal < t->mbc_gain[g] ? 0.05f : 0.1f)
                        * (goal - t->mbc_gain[g]);
        for (int i = first; i < b; i++) {
            gain[i] += t->mbc_gain[g];
            level[i] += t->mbc_gain[g];
        }
    }

    /* Isolated bands are limited alone; the rest partly move together. */
    float red[BANDS], linked = 0;
    int on = internal && *t->port[P_REG_ON] > 0.5f;
    for (int i = 0; i < BANDS; i++) {
        red[i] = on ? reduction(level[i], *t->port[P_THR + i], 0, REG_KNEE_DB)
                    : 0;
        if (*t->port[P_ISO + i] < 0.5f)
            linked = fmaxf(linked, red[i]);
    }
    for (int i = 0; i < BANDS; i++) {
        if (*t->port[P_ISO + i] < 0.5f)
            red[i] = fmaxf(red[i], TIMBRE * linked);
        t->reg_gain[i] += frame_coef(t, -red[i] < t->reg_gain[i] ? 0.004f : 0.12f)
                        * (-red[i] - t->reg_gain[i]);
    }
}

static float at_bin(const Tuning *t, const float *gain, int k)
{
    int lo = t->bin_lo[k];
    return gain[lo] + t->bin_frac[k] * (gain[lo + 1] - gain[lo]);
}

static void process_frame(Tuning *t, int enabled, int output)
{
    static const float norm = 8.0f / ((float)N * N); /* full-scale sine = 0 dB */
    float re[N], im[N];
    float complex left[HALF + 1], right[HALF + 1], mid[HALF + 1];
    float centre[BANDS] = {0}, sides[BANDS] = {0};
    float pl[BANDS] = {0}, pr[BANDS] = {0}, power[BANDS], gain[BANDS];

    update_bands(t);
    if (t->idle[3] < N)
        t->sides = 1;
    else if (t->idle[2] >= N)
        t->sides = 0;
    update_virtualizer(t, output == OUT_HEADPHONES,
                       enabled ? *t->port[P_SURROUND] : 0,
                       *t->port[P_SURROUND_BOOST],
                       output == OUT_EXTERNAL ? EXTERNAL_ANGLE
                                              : *t->port[P_SPEAKER_ANGLE]);

    memset(mid, 0, sizeof mid);
    memset(left, 0, sizeof left); /* holds the side signal until the end */
    for (int p = 0; p < PAIRS; p++) {
        if (t->idle[p] >= N)
            continue;
        for (unsigned i = 0; i < N; i++) {
            unsigned j = (t->pos + i) % N;
            re[i] = t->in[2 * p][j] * t->window[i];
            im[i] = t->in[2 * p + 1][j] * t->window[i];
        }
        fft(t, re, im);
        for (int k = 0; k <= HALF; k++) {
            int n = (N - k) % N, b = t->bin_band[k];
            float complex z = re[k] + I * im[k], y = re[n] - I * im[n];
            float complex l = 0.5f * (z + y), r = -0.5f * I * (z - y);
            /* The centre and LFE both belong to the middle of the image. */
            float complex m = p == 1 ? l + DOWNMIX * r : 0.5f * (l + r);
            float complex s = p == 1 ? 0 : 0.5f * (l - r);
            m *= t->mid[p][k];
            s *= t->side[p][k];
            float pm = crealf(m) * crealf(m) + cimagf(m) * cimagf(m);
            float ps = crealf(s) * crealf(s) + cimagf(s) * cimagf(s);
            centre[b] += p < 2 ? pm : 0;
            sides[b] += p < 2 ? ps : pm + ps;
            mid[k] += m;
            left[k] += s;
        }
    }

    update_dialog(t, centre, sides, enabled ? *t->port[P_DIALOG] : 0);
    for (int k = 0; k <= HALF; k++) {
        float complex m = mid[k] * from_db(at_bin(t, t->dialog_gain, k));
        float complex s = left[k];
        int b = t->bin_band[k];
        left[k] = m + s;
        right[k] = m - s;
        if (k > 0 && k < HALF) {
            pl[b] += crealf(left[k] * conjf(left[k]));
            pr[b] += crealf(right[k] * conjf(right[k]));
        }
    }
    for (int b = 0; b < BANDS; b++) {
        pl[b] *= norm;
        pr[b] *= norm;
        power[b] = fmaxf(pl[b], pr[b]);
    }
    update_leveler(t, pl, pr, *t->port[P_LEVELER], *t->port[P_LEVEL_TARGET]);
    compute_gains(t, power, gain, output == OUT_INTERNAL);

    const float scale = 1.0f / (2.0f * N);
    for (int k = 0; k <= HALF; k++) {
        /* The regulator protects the speaker, so a bin always gets at least
         * the full reduction of its band; only neighbours are interpolated. */
        float g = scale;
        if (enabled)
            g *= from_db(at_bin(t, gain, k)
                         + fminf(at_bin(t, t->reg_gain, k),
                                 t->reg_gain[t->bin_band[k]]));
        float complex l = g * left[k], r = g * right[k];
        int n = (N - k) % N;
        re[n] = crealf(l) + cimagf(r);
        im[n] = crealf(r) - cimagf(l);
        re[k] = crealf(l) - cimagf(r);
        im[k] = cimagf(l) + crealf(r);
    }
    /* Inverse FFT: the forward one with real and imaginary parts swapped. */
    fft(t, im, re);
    for (unsigned i = 0; i < N; i++) {
        unsigned j = (t->pos + i) % N;
        t->ola_l[j] += re[i] * t->window[i];
        t->ola_r[j] += im[i] * t->window[i];
    }
}

/*
 * Look-ahead limiter. The gain is the minimum required over the look-ahead,
 * then averaged over that same span: smooth, and never above the ceiling.
 */
static void limit(Tuning *t, float ceiling, float *l, float *r)
{
    float peak = fmaxf(fabsf(*l), fabsf(*r));
    float need = peak > ceiling ? ceiling / peak : 1.0f;
    const unsigned cap = LOOKAHEAD + 1;

    while (t->hold_len &&
           t->hold_val[(t->hold_head + t->hold_len - 1) % cap] >= need)
        t->hold_len--;
    if (t->hold_len && t->hold_idx[t->hold_head] + LOOKAHEAD < t->lim_n) {
        t->hold_head = (t->hold_head + 1) % cap;
        t->hold_len--;
    }
    unsigned tail = (t->hold_head + t->hold_len) % cap;
    t->hold_val[tail] = need;
    t->hold_idx[tail] = t->lim_n++;
    t->hold_len++;

    float hold = t->hold_val[t->hold_head];
    t->lim_env += t->lim_release * (1.0f - t->lim_env);
    if (hold < t->lim_env)
        t->lim_env = hold;

    unsigned p = t->lim_pos;
    t->box_sum += (double)t->lim_env - t->box[p];
    t->box[p] = t->lim_env;
    float g = (float)(t->box_sum / LOOKAHEAD);

    float dl = t->dly_l[p], dr = t->dly_r[p];
    t->dly_l[p] = *l; t->dly_r[p] = *r;
    t->lim_pos = (p + 1) % LOOKAHEAD;
    *l = clampf(dl * g, -ceiling, ceiling);
    *r = clampf(dr * g, -ceiling, ceiling);
}

static LADSPA_Handle instantiate(const LADSPA_Descriptor *d, unsigned long rate)
{
    (void)d;
    Tuning *t = calloc(1, sizeof *t);
    if (!t)
        return NULL;
    t->rate = (float)rate;
    for (unsigned i = 0; i < N; i++) {
        t->window[i] = (float)sin(M_PI * i / N); /* square root of Hann */
        unsigned r = 0;
        for (unsigned bit = 1, v = i; bit < N; bit <<= 1, v >>= 1)
            r = (r << 1) | (v & 1);
        t->rev[i] = r;
    }
    for (unsigned i = 0; i < HALF; i++) {
        t->cos_t[i] = (float)cos(2 * M_PI * i / N);
        t->sin_t[i] = (float)sin(2 * M_PI * i / N);
    }
    t->lim_release = 1.0f - expf(-1.0f / (0.08f * (float)rate));
    return t;
}

static void activate(LADSPA_Handle h)
{
    Tuning *t = h;
    memset(t->in, 0, sizeof t->in);
    memset(t->ola_l, 0, sizeof t->ola_l);
    memset(t->ola_r, 0, sizeof t->ola_r);
    memset(t->dialog_gain, 0, sizeof t->dialog_gain);
    memset(t->ieq_power, 0, sizeof t->ieq_power);
    memset(t->ieq_gain, 0, sizeof t->ieq_gain);
    memset(t->mbc_gain, 0, sizeof t->mbc_gain);
    memset(t->reg_gain, 0, sizeof t->reg_gain);
    memset(t->dly_l, 0, sizeof t->dly_l);
    memset(t->dly_r, 0, sizeof t->dly_r);
    t->ieq_primed = t->loudness_primed = t->sides = 0;
    t->loudness = t->level_gain = 0;
    for (int p = 0; p < PAIRS; p++)
        t->idle[p] = N;
    t->pos = t->hop_count = 0;
    t->hold_head = t->hold_len = t->lim_pos = 0;
    t->lim_n = 0;
    t->lim_env = 1.0f;
    for (int i = 0; i < LOOKAHEAD; i++)
        t->box[i] = 1.0f;
    t->box_sum = LOOKAHEAD;
}

static void connect_port(LADSPA_Handle h, unsigned long port, LADSPA_Data *data)
{
    ((Tuning *)h)->port[port] = data;
}

static void run(LADSPA_Handle h, unsigned long count)
{
    Tuning *t = h;
    int output = (int)(*t->port[P_OUTPUT] + 0.5f);
    int enabled = *t->port[P_ENABLED] > 0.5f;
    float ceiling = from_db(clampf(*t->port[P_CEILING], -12, 0));

    if (t->port[P_LATENCY])
        *t->port[P_LATENCY] = N + LOOKAHEAD;
    for (unsigned long i = 0; i < count; i++) {
        /* Read before writing: the host may process in place. */
        unsigned p = t->pos;
        for (int c = 0; c < 2 * PAIRS; c++) {
            float x = finite_or_zero(t->port[P_IN + c][i]);
            t->in[c][p] = x;
            if (x != 0)
                t->idle[c / 2] = 0;
        }
        for (int c = 0; c < PAIRS; c++)
            t->idle[c] += t->idle[c] < N;
        float ol = t->ola_l[p], or = t->ola_r[p];
        t->ola_l[p] = t->ola_r[p] = 0;
        t->pos = (p + 1) % N;
        if (++t->hop_count == HOP) {
            t->hop_count = 0;
            process_frame(t, enabled, output);
        }
        limit(t, enabled ? ceiling : 1.0f, &ol, &or);
        t->port[P_OUT_L][i] = ol;
        t->port[P_OUT_R][i] = or;
    }
}

static void cleanup(LADSPA_Handle h) { free(h); }

static LADSPA_PortDescriptor port_desc[P_COUNT];
static LADSPA_PortRangeHint port_hint[P_COUNT];
static char port_name_buf[P_COUNT][24];
static const char *port_names[P_COUNT];

static LADSPA_Descriptor descriptor = {
    .UniqueID = 0, /* development range */
    .Label = "speaker_tuning",
    .Name = "Laptop speaker tuning",
    .Maker = "vivobook-speaker-tuning",
    .Copyright = "MIT",
    .PortCount = P_COUNT,
    .PortDescriptors = port_desc,
    .PortNames = port_names,
    .PortRangeHints = port_hint,
    .instantiate = instantiate,
    .connect_port = connect_port,
    .activate = activate,
    .run = run,
    .cleanup = cleanup,
};

__attribute__((constructor)) static void init_descriptor(void)
{
    static const char *fixed[P_MB_TOP] = {
        "In FL", "In FR", "In FC", "In LFE", "In RL", "In RR", "In SL", "In SR",
        "Out L", "Out R", "latency", "Enabled", "Output",
        "Pregain", "Ceiling", "IEQ Amount", "MBC", "Regulator",
        "Surround", "Surround Boost", "Speaker Angle",
        "Dialog", "Leveler", "Level Target", "Attenuation",
    };
    static const struct { int first, count; const char *name; } arrays[] = {
        {P_MB_TOP, GROUPS, "MB Top"}, {P_MB_THR, GROUPS, "MB Thr"},
        {P_MB_SLOPE, GROUPS, "MB Slope"}, {P_FREQ, BANDS, "Freq"},
        {P_EQ, BANDS, "EQ"}, {P_IEQ, BANDS, "IEQ"},
        {P_USER, BANDS, "User"}, {P_LOUD, BANDS, "Loud"},
        {P_THR, BANDS, "Thr"}, {P_ISO, BANDS, "Iso"},
    };

    for (int i = 0; i < P_COUNT; i++) {
        port_desc[i] = LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL;
        port_names[i] = port_name_buf[i];
        if (i < P_MB_TOP)
            snprintf(port_name_buf[i], sizeof port_name_buf[i], "%s", fixed[i]);
    }
    for (int i = 0; i < 2 * PAIRS; i++)
        port_desc[P_IN + i] = LADSPA_PORT_INPUT | LADSPA_PORT_AUDIO;
    port_desc[P_OUT_L] = port_desc[P_OUT_R] = LADSPA_PORT_OUTPUT | LADSPA_PORT_AUDIO;
    port_desc[P_LATENCY] = LADSPA_PORT_OUTPUT | LADSPA_PORT_CONTROL;
    for (unsigned a = 0; a < sizeof arrays / sizeof *arrays; a++)
        for (int i = 0; i < arrays[a].count; i++)
            snprintf(port_name_buf[arrays[a].first + i], sizeof port_name_buf[0],
                     "%s %d", arrays[a].name, i + 1);
}

__attribute__((visibility("default")))
const LADSPA_Descriptor *ladspa_descriptor(unsigned long index)
{
    return index == 0 ? &descriptor : NULL;
}
