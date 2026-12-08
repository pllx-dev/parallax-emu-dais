-- Actual process/zone memory only; this observer never changes flags or rules.
local install = '@INSTALL@'
local timer = 'parallax_hz_probe_' .. install
local function publish()
    local f = io.open('/proc/self/stat', 'r')
    assert(f, 'hotzones observer cannot read process identity')
    local stat = f:read('*a');f:close()
    local pid, tail = stat:match('^(%d+)%s+%(.+%)%s+(.*)$')
    assert(pid and tail, 'hotzones observer malformed process identity')
    local fields = {}
    for value in tail:gmatch('%S+') do fields[#fields+1] = value end
    local tick = fields[20]
    assert(tick and tonumber(tick) and tonumber(tick) > 0, 'hotzones observer missing process start tick')
    local zone, instance, version = eq.get_zone_id(), eq.get_zone_instance_id(), eq.get_zone_instance_version()
    -- GetRuleSet is the configured zone field, NOT RuleManager's active ID.
    local configured = eq.get_zone():GetRuleSet()
    local raw = eq.get_rule('Zone:HotZoneBonus')
    local value = table.concat({'v1',tostring(os.time()),pid,tick,tostring(zone),tostring(instance),tostring(version),eq.is_hotzone() and '1' or '0',tostring(configured),raw},'|')
    eq.set_data('parallax_hz_probe_'..install..'_'..zone..'_'..instance,value,'180')
    return true
end
-- Encounter-owned timers work without any NPC or Zone:UseZoneController.
function event_encounter_load(e)
    eq.set_timer(timer,15000)
end
function event_timer(e)
    if e.timer ~= timer then return 0 end
    -- Let the engine retain errors; never silently discard a failed probe.
    publish()
    return 0
end
