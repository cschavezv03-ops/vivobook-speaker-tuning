-- Tells the filter what it is playing through. Speakers and headphones share
-- one ALSA sink, so the filter cannot find out by itself.
--   speakers / headphones: the filter runs, in the matching mode
--   any other output:      the filter is taken out of the path

cutils = require ("common-utils")
log = Log.open_topic ("s-speaker-tuning")

FILTER_NODE = "speaker_tuning"

local args = (...) and (...):parse () or {}
local target_sink = args ["target.sink"]
local sent = {}

-- Returns "speakers", "headphones" or "other", and the attenuation set by the
-- volume control in dB.
local function active_output (device)
  for p in device:iterate_params ("Route") do
    local route = cutils.parseParam (p, "Route")
    if route and route.direction == "Output" then
      local name = route.name:lower ()
      local kind = "other"
      if name:find ("speaker", 1, true) then
        kind = "speakers"
      elseif name:find ("headphone", 1, true) or name:find ("headset", 1, true) then
        kind = "headphones"
      end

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
      return kind, attenuation
    end
  end
  return "other", 0
end

local function update (source)
  local nodes = source:call ("get-object-manager", "node")
  local filter = nodes:lookup { Constraint { "node.name", "=", FILTER_NODE } }
  local sink = nodes:lookup { Constraint { "node.name", "=", target_sink } }
  if not filter or not sink then
    return
  end

  local device = source:call ("get-object-manager", "device"):lookup {
    Constraint { "bound-id", "=", sink.properties ["device.id"], type = "gobject" }
  }
  local metadata = source:call ("get-object-manager", "metadata"):lookup {
    Constraint { "metadata.name", "=", "filters" }
  }
  if not device or not metadata then
    return
  end

  local id = filter ["bound-id"]
  local kind, attenuation = active_output (device)
  local disabled = tostring (kind == "other")
  if metadata:find (id, "filter.smart.disabled") ~= disabled then
    log:info ("output is " .. kind)
    metadata:set (id, "filter.smart.disabled", "Spa:String:JSON", disabled)
  end

  local serial = filter.properties ["object.serial"]
  if sent.serial ~= serial or sent.kind ~= kind or
      sent.attenuation ~= attenuation then
    sent = { serial = serial, kind = kind, attenuation = attenuation }
    filter:set_param ("Props", Pod.Object {
      "Spa:Pod:Object:Param:Props", "Props",
      params = Pod.Struct {
        "tuning:Headphones", Pod.Float (kind == "headphones" and 1 or 0),
        "tuning:Attenuation", Pod.Float (attenuation),
      }
    })
  end
end

SimpleEventHook {
  name = "speaker-tuning/route-changed",
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "device-params-changed" },
      Constraint { "event.subject.param-id", "=", "Route" },
    },
  },
  execute = function (event)
    update (event:get_source ())
  end
}:register ()

SimpleEventHook {
  name = "speaker-tuning/node-added",
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "node-added" },
      Constraint { "node.name", "c", FILTER_NODE, target_sink },
    },
  },
  execute = function (event)
    update (event:get_source ())
  end
}:register ()
