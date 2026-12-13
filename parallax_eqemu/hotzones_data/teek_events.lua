local info = require("parallax_teek")
function event_encounter_load(e)
    eq.register_player_event(Event.connect, info.login)
    eq.set_timer("teek", 15000)
end
function event_timer(e)
    if e.timer == "teek" then info.tick() end
end
