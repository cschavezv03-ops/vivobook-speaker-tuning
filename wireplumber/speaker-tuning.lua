-- Keeps the filter in front of whatever output is in use, and tells it what
-- it is playing through:
--   internal    the laptop's speakers: full speaker tuning
--   headphones  wired, USB or Bluetooth
--   external    other speakers, such as a monitor or a Bluetooth speaker
--   off         the filter is taken out of the path
-- The user can override the choice for each output except the internal
-- speakers (setting "speaker-tuning.outputs").

cutils = require ("common-utils")
log = Log.open_topic ("s-speaker-tuning")

FILTER_NODE = "speaker_tuning"
SETTING = "speaker-tuning.outputs"
MODES = { internal = 0, headphones = 1, external = 2 }

local args = (...) and (...):parse () or {}
local internal_sink = args ["internal.sink"]
local sent = {}

local function contains (text, words)
  text = (text or ""):lower ()
  for _, word in ipairs (words) do
    if text:find (word, 1, true) then
      return true
    end
  end
  return false
end

local EXTERNAL = { "speaker", "soundbar", "hifi", "car", "portable", "dock",
                   "monitor", "tv" }

-- The active route of the sink and the attenuation of its volume in dB.
local function read_route (device, sink)
  local index = tonumber (sink.properties ["card.profile.device"])
  if device then
    for p in device:iterate_params ("Route") do
      local route = cutils.parseParam (p, "Route")
      if route and route.direction == "Output" and
          (index == nil or route.device == index) then
        local props = route.props and (route.props.properties or route.props) or {}
        local volume = 0
        for _, v in ipairs (props.channelVolumes or {}) do
          if type (v) == "number" then
            volume = math.max (volume, v)
          end
        end
        local attenuation = 0
        if volume > 0 and volume < 1 then
          attenuation = -20 * math.log (volume, 10)
        end
        return route.name:lower (), attenuation
      end
    end
  end
  return "", 0
end

-- What the output most likely is, how it is connected, and whether the user
-- may choose something else.
local function classify (sink, device, route)
  local p = sink.properties
  local d = device and device.properties or {}
  local form = d ["device.form-factor"] or p ["device.form-factor"]
  local channels = tonumber (p ["audio.channels"]) or 2

  if p ["device.api"] == "bluez5" or contains (p ["node.name"], { "bluez_output" }) then
    -- During calls the link is mono and already processed for speech.
    if channels < 2 or
        contains (p ["api.bluez5.profile"], { "headset", "hfp", "hsp" }) then
      return "off", "bluetooth", false
    end
    return contains (form, EXTERNAL) and "external" or "headphones",
        "bluetooth", true
  end

  if contains (p ["node.name"], { "hdmi" }) or contains (route, { "hdmi" }) then
    -- A receiver with more than two channels places them better than we can.
    if channels > 2 then
      return "off", "hdmi", false
    end
    return "external", "hdmi", true
  end

  local bus = d ["device.bus"] or p ["device.bus"]
  if p ["device.api"] == "alsa" and bus ~= "usb" and
      contains (route, { "speaker" }) then
    return "internal", "internal", false
  end
  if contains (route, { "headphone", "headset" }) then
    return "headphones", "wired", true
  end

  if bus == "usb" or contains (p ["node.name"], { ".usb-" }) then
    if channels > 2 then
      return "off", "usb", true
    end
    -- Wireless dongles rarely say what they are; most drive headphones.
    local name = (form or "") .. " " .. (p ["node.description"] or "") ..
        " " .. (d ["device.description"] or "")
    return contains (name, { "speaker", "soundbar", "dock", "monitor" })
        and "external" or "headphones", "usb", true
  end
  if contains (route, { "lineout", "line-out" }) then
    return "external", "wired", true
  end
  return "off", "other", true
end

local function default_sink (nodes)
  local metadata = cutils.get_default_metadata_object ()
  local value = metadata and metadata:find (0, "default.audio.sink")
  local name = value and Json.Raw (value):parse ().name
  if not name or name == FILTER_NODE then
    name = sent.sink or internal_sink or ""
  end
  return nodes:lookup { Constraint { "node.name", "=", name } }
end

local function set (metadata, id, key, value)
  if metadata:find (id, key) ~= value then
    metadata:set (id, key, "Spa:String:JSON", value)
  end
end

local function update ()
  local nodes = cutils.get_object_manager ("node")
  local metadata = cutils.get_object_manager ("metadata"):lookup {
    Constraint { "metadata.name", "=", "filters" }
  }
  local filter = nodes:lookup { Constraint { "node.name", "=", FILTER_NODE } }
  local sink = default_sink (nodes)
  if not metadata or not filter or not sink then
    return
  end

  local name = sink.properties ["node.name"]
  local device_id = sink.properties ["device.id"]
  local device = device_id and cutils.get_object_manager ("device"):lookup {
    Constraint { "bound-id", "=", device_id, type = "gobject" }
  }
  local route, attenuation = read_route (device, sink)
  local auto, connection, optional = classify (sink, device, route)

  -- One sink can lead to different outputs: the headphone jack, for example.
  local key = route ~= "" and (name .. "#" .. route) or name
  local kind = auto
  if optional then
    local chosen = Settings.get (SETTING)
    chosen = chosen and chosen:parse () [key]
    if chosen == "headphones" or chosen == "external" or chosen == "off" then
      kind = chosen
    end
  end

  local id = filter ["bound-id"]
  local serial = filter.properties ["object.serial"]
  if kind ~= "off" and (sent.serial ~= serial or sent.kind ~= kind or
      sent.attenuation ~= attenuation) then
    filter:set_param ("Props", Pod.Object {
      "Spa:Pod:Object:Param:Props", "Props",
      params = Pod.Struct {
        "tuning:Output", Pod.Float (MODES [kind]),
        "tuning:Attenuation", Pod.Float (attenuation),
      }
    })
  end
  sent = { serial = serial, sink = name, kind = kind, attenuation = attenuation }

  set (metadata, id, "filter.smart.target",
      Json.Object { ["node.name"] = name }:get_data ())
  set (metadata, id, "filter.smart.disabled", tostring (kind == "off"))
  -- For the control panel.
  set (metadata, id, "speaker-tuning.output", Json.Object {
    key = key, kind = kind, auto = auto, connection = connection,
    optional = optional,
    name = (device and device.properties ["device.description"])
        or sink.properties ["node.description"] or name,
  }:get_data ())
end

SimpleEventHook {
  name = "speaker-tuning/update",
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "device-params-changed" },
      Constraint { "event.subject.param-id", "=", "Route" },
    },
    EventInterest {
      Constraint { "event.type", "=", "node-added" },
      Constraint { "media.class", "=", "Audio/Sink" },
    },
    EventInterest {
      Constraint { "event.type", "=", "metadata-changed" },
      Constraint { "metadata.name", "=", "default" },
      Constraint { "event.subject.key", "=", "default.audio.sink" },
    },
  },
  execute = update
}:register ()

Settings.subscribe (SETTING, update)
