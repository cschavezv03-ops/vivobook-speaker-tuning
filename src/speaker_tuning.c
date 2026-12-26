/*
 * speaker_tuning - stereo laptop speaker processor (LADSPA).
 *
 * Runs, from a DAX3-style 20-band tuning, the stages that Windows applies to
 * the internal speakers:
 *
 *   pre-gain -> adaptive EQ -> speaker EQ -> 3-group compressor
 *            -> 20-band regulator -> look-ahead peak limiter
 *
 * Everything up to the regulator is computed as one gain curve per STFT frame
 * and applied once, so the stages add no phase distortion between bands.
 * This is an independent implementation; it contains no Dolby code.
 */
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

enum {
    P_IN_L, P_IN_R, P_OUT_L, P_OUT_R, P_LATENCY,
    P_ENABLED, P_PREGAIN, P_CEILING, P_IEQ_AMOUNT, P_MBC_ON, P_REG_ON,
    P_MB_TOP,
    P_MB_THR = P_MB_TOP + GROUPS,
    P_MB_SLOPE = P_MB_THR + GROUPS,
    P_FREQ = P_MB_SLOPE + GROUPS,
    P_EQ = P_FREQ + BANDS,
    P_IEQ = P_EQ + BANDS,
    P_THR = P_IEQ + BANDS,
    P_ISO = P_THR + BANDS,
    P_COUNT = P_ISO + BANDS
};

typedef struct {
    LADSPA_Data *port[P_COUNT];
    float rate;

    float window[N], cos_t[HALF], sin_t[HALF];
    unsigned rev[N];

    /* The two channels travel as the real and imaginary part of one signal. */
    float in_l[N], in_r[N], ola_l[N], ola_r[N];
    unsigned pos, hop_count;

    float freq[BANDS];
    int bin_band[HALF + 1];     /* band that owns the energy of a bin */
    int bin_lo[HALF + 1];       /* interpolation segment and position */
    float bin_frac[HALF + 1];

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
static void compute_gains(Tuning *t, const float *power, float *gain)
{
    float pre = *t->port[P_PREGAIN], level[BANDS];

    update_ieq(t, power, *t->port[P_IEQ_AMOUNT]);
    for (int b = 0; b < BANDS; b++) {
        gain[b] = pre + t->ieq_gain[b] + *t->port[P_EQ + b];
        level[b] = power_db(power[b]) + gain[b];
    }

    int b = 0;
    for (int g = 0; g < GROUPS; g++) {
        int first = b, top = (int)*t->port[P_MB_TOP + g];
        double sum = 0;
        for (; b < top && b < BANDS; b++)
            sum += pow(10.0, level[b] / 10.0);
        float goal = 0;
        if (*t->port[P_MBC_ON] > 0.5f)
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
    int on = *t->port[P_REG_ON] > 0.5f;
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

static void process_frame(Tuning *t, int enabled)
{
    float re[N], im[N], pl[BANDS] = {0}, pr[BANDS] = {0};
    float power[BANDS], gain[BANDS];
    const float norm = 8.0f / ((float)N * N); /* full-scale sine = 0 dB */

    for (unsigned i = 0; i < N; i++) {
        unsigned j = (t->pos + i) % N;
        re[i] = t->in_l[j] * t->window[i];
        im[i] = t->in_r[j] * t->window[i];
    }
    fft(t, re, im);

    update_bands(t);
    for (int k = 1; k < HALF; k++) {
        float a = re[k], b = im[k], c = re[N - k], d = im[N - k];
        int band = t->bin_band[k];
        pl[band] += 0.25f * ((a + c) * (a + c) + (b - d) * (b - d));
        pr[band] += 0.25f * ((b + d) * (b + d) + (a - c) * (a - c));
    }
    for (int b = 0; b < BANDS; b++)
        power[b] = norm * fmaxf(pl[b], pr[b]);

    compute_gains(t, power, gain);

    /* Real, symmetric gains act equally on both packed channels. The inverse
     * FFT is the forward one with the real and imaginary parts swapped. */
    const float scale = 1.0f / (2.0f * N);
    for (int k = 0; k <= HALF; k++) {
        /* The regulator protects the speaker, so a bin always gets at least
         * the full reduction of its band; only neighbours are interpolated. */
        float g = scale;
        if (enabled)
            g *= from_db(at_bin(t, gain, k)
                         + fminf(at_bin(t, t->reg_gain, k),
                                 t->reg_gain[t->bin_band[k]]));
        re[k] *= g; im[k] *= g;
        if (k > 0 && k < HALF) {
            re[N - k] *= g; im[N - k] *= g;
        }
    }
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
    memset(t->in_l, 0, sizeof t->in_l);
    memset(t->in_r, 0, sizeof t->in_r);
    memset(t->ola_l, 0, sizeof t->ola_l);
    memset(t->ola_r, 0, sizeof t->ola_r);
    memset(t->ieq_power, 0, sizeof t->ieq_power);
    memset(t->ieq_gain, 0, sizeof t->ieq_gain);
    memset(t->mbc_gain, 0, sizeof t->mbc_gain);
    memset(t->reg_gain, 0, sizeof t->reg_gain);
    memset(t->dly_l, 0, sizeof t->dly_l);
    memset(t->dly_r, 0, sizeof t->dly_r);
    t->ieq_primed = 0;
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
    int enabled = *t->port[P_ENABLED] > 0.5f;
    float ceiling = from_db(clampf(*t->port[P_CEILING], -12, 0));

    if (t->port[P_LATENCY])
        *t->port[P_LATENCY] = N + LOOKAHEAD;
    for (unsigned long i = 0; i < count; i++) {
        /* Read before writing: the host may process in place. */
        float l = finite_or_zero(t->port[P_IN_L][i]);
        float r = finite_or_zero(t->port[P_IN_R][i]);
        unsigned p = t->pos;
        float ol = t->ola_l[p], or = t->ola_r[p];
        t->ola_l[p] = t->ola_r[p] = 0;
        t->in_l[p] = l; t->in_r[p] = r;
        t->pos = (p + 1) % N;
        if (++t->hop_count == HOP) {
            t->hop_count = 0;
            process_frame(t, enabled);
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
        "In L", "In R", "Out L", "Out R", "latency",
        "Enabled", "Pregain", "Ceiling", "IEQ Amount", "MBC", "Regulator",
    };
    static const struct { int first, count; const char *name; } arrays[] = {
        {P_MB_TOP, GROUPS, "MB Top"}, {P_MB_THR, GROUPS, "MB Thr"},
        {P_MB_SLOPE, GROUPS, "MB Slope"}, {P_FREQ, BANDS, "Freq"},
        {P_EQ, BANDS, "EQ"}, {P_IEQ, BANDS, "IEQ"},
        {P_THR, BANDS, "Thr"}, {P_ISO, BANDS, "Iso"},
    };

    for (int i = 0; i < P_COUNT; i++) {
        port_desc[i] = LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL;
        port_names[i] = port_name_buf[i];
        if (i < P_MB_TOP)
            snprintf(port_name_buf[i], sizeof port_name_buf[i], "%s", fixed[i]);
    }
    port_desc[P_IN_L] = port_desc[P_IN_R] = LADSPA_PORT_INPUT | LADSPA_PORT_AUDIO;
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
