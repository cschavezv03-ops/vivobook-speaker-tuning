-- Keeps the speaker tuning filter active only while the internal speakers are
-- the active route. Speakers and headphones share one ALSA sink, so a filter
-- target alone cannot tell them apart.

cutils = require ("common-utils")
log = Log.open_topic ("s-speaker-tuning")

FILTER_NODE = "speaker_tuning"

local args = (...) and (...):parse () or {}
local target_sink = args ["target.sink"]

local function speakers_active (device)
  for p in device:iterate_params ("Route") do
    local route = cutils.parseParam (p, "Route")
    if route and route.direction == "Output" and
        route.name:lower ():find ("speaker", 1, true) then
      return true
    end
  end
  return false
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

  local disabled = tostring (not speakers_active (device))
  local id = filter ["bound-id"]
  if metadata:find (id, "filter.smart.disabled") ~= disabled then
    log:info ("filter disabled: " .. disabled)
    metadata:set (id, "filter.smart.disabled", "Spa:String:JSON", disabled)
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
