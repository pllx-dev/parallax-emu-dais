local M = {}

local function query(sql, args)
    local db = Database()
    local stmt = db:prepare(sql)
    if args then stmt:execute(args) else stmt:execute() end
    return db, stmt
end

-- A NULL bulletin or expired engine observation is different from an observed empty set.
local function read()
    local db, stmt = query([[
        SELECT b.id AS confirmed, z.zoneidnumber AS id, z.long_name AS name, z.min_level, z.max_level,
               JSON_VALUE(b.payload,'$.bonus_percent') AS bonus, JSON_VALUE(b.payload,'$.next_change_at_utc') AS ends
        FROM parallax_server s
        LEFT JOIN parallax_hotzones_bulletin b ON b.id=s.id AND b.payload IS NOT NULL
          AND b.observed_until>=UNIX_TIMESTAMP() AND JSON_VALUE(b.payload,'$.era')=s.era
        LEFT JOIN JSON_TABLE(b.payload,'$.zones[*]' COLUMNS(zone_id INT PATH '$[0]')) j ON TRUE
        LEFT JOIN zone z ON z.zoneidnumber=j.zone_id AND z.version=0 AND z.expansion<=s.era
        WHERE s.id=1 AND s.hotzones=1 ORDER BY z.zoneidnumber]])
    local result = {zones={}}
    local row = stmt:fetch_hash()
    while row do
        result.confirmed = tonumber(row.confirmed) == 1
        if tonumber(row.id) then
            table.insert(result.zones, {id=tonumber(row.id), name=row.name, low=tonumber(row.min_level),
                high=tonumber(row.max_level), bonus=tonumber(row.bonus), ends=row.ends})
        end
        row = stmt:fetch_hash()
    end
    stmt:close()
    db:close()
    return result
end

local function detail(z)
    local text = z.name .. " (+" .. z.bonus .. "% XP)"
    if z.low and z.low > 0 and z.high and z.high < 255 then
        text = text .. ", levels " .. z.low .. "–" .. z.high
    elseif z.low and z.low > 0 then
        text = text .. ", level " .. z.low .. " and up"
    elseif z.high and z.high < 255 then
        text = text .. ", up to level " .. z.high
    end
    if z.ends and z.ends ~= "null" then text = text .. ", changes at " .. z.ends end
    return text
end

function M.say(e)
    local message = e.message:lower()
    local id = message:match("^hotzone (%d+)$")
    if not id and not message:match("^hail") then return end
    local info = read()
    if not info.confirmed then
        e.other:Message(15, "I can't confirm the current hot zones just now. Please ask again shortly.")
    elseif #info.zones == 0 then
        e.other:Message(15, "There are no hot zones right now.")
    elseif id then
        for _, z in ipairs(info.zones) do
            if z.id == tonumber(id) then e.other:Message(15, detail(z)); return end
        end
        e.other:Message(15, "That zone is no longer active. Hail me for the current list.")
    else
        e.other:Message(15, "These hot zones are active now:")
        for _, z in ipairs(info.zones) do
            e.other:Message(15, detail(z) .. " " .. eq.say_link("hotzone " .. z.id, true, "Details"))
        end
    end
end

function M.login(e)
    local names = {}
    for _, z in ipairs(read().zones) do table.insert(names, z.name .. " (+" .. z.bonus .. "% XP)") end
    if #names > 0 then
        e.self:Message(15, "Active hot zones: " .. table.concat(names,", ") .. ". Ask Franklin Teek in the Plane of Knowledge.")
    end
end

function M.tick()
    if eq.get_zone_id() == 202 and eq.get_zone_instance_id() == 0 then
        local db, stmt = query([[SELECT hotzones=1 AND EXISTS (
            SELECT 1 FROM spawn2 s JOIN spawnentry e ON e.spawngroupID=s.spawngroupID
            JOIN npc_types n ON n.id=e.npcID WHERE s.id=148687 AND s.spawngroupID=110202
            AND s.zone='poknowledge' AND n.id=202449 AND n.name='Franklin_Teek')
            FROM parallax_server WHERE id=1]])
        local row = stmt:fetch()
        local on = row and tonumber(row[1]) == 1
        stmt:close()
        db:close()
        local entities = eq.get_entity_list()
        local npc = entities:GetNPCByNPCTypeID(202449)
        local spot = entities:GetSpawnByID(148687)
        if spot.valid and spot:SpawnGroupID() == 110202 then
            if on and not spot:Enabled() then spot:Enable(); spot:Repop() end
            if not on and spot:Enabled() then spot:Disable() end
        elseif on and not npc.valid then
            eq.unique_spawn(202449,0,0,1252,-346,-125,182)
        end
        if not on and npc.valid then
            npc:Depop(false)
        end
        local present = entities:GetNPCByNPCTypeID(202449).valid
        eq.set_data("parallax_teek_pok_present", present and "1" or "0", "60")
    end
    local occupied = false
    for client in eq.get_entity_list():GetClientList().entries do occupied = true; break end
    if not occupied then return end
    local db, stmt = query("SELECT id,message FROM parallax_hotzones_announcements WHERE expires>UNIX_TIMESTAMP() ORDER BY id LIMIT 1")
    local row = stmt:fetch()
    local id, message
    if row then id, message = row[1], row[2] end
    stmt:close()
    if id then
        local claim = db:prepare("DELETE FROM parallax_hotzones_announcements WHERE id=? AND expires>UNIX_TIMESTAMP()")
        claim:execute({id})
        if claim:rows_affected() == 1 then eq.world_emote(15, message) end
        claim:close()
    end
    db:close()
end

return M
