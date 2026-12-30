"""What stands on a key: the keyboard and the mouse, drawn, under Assist > Bindings > Keyboard, mouse (0.53.0).

bindlist.bound() has a line for every action on a key or a mouse button. face() gives such a line what the drawing
needs (ui/keyboard.js):

- "at": where it answers: the pilot's seat, a turret, on foot, in EVA, in a ground vehicle. The same key does different
  things in each, so the page shows one place at a time. By the action's section in the game's list (press.PLACE).
- "held" and "cap": what is held with it, and the key itself. The game writes "f5+lalt" and "lalt+n" alike.
- "word": one or two words that fit on a key. The game's own names are far too long for that ("Cycle Lock - Hostiles -
  Forward"), so there is a list of short ones here, and a rule for what a patch brings.
- "mode": the ship's operator mode it belongs to, when it has one: guns and missiles share keys.
- "rank": what stands first on a key with several.
"""

from __future__ import annotations

import re

from . import layout, press

PLACES = (press.SEAT, press.TURRET, press.FOOT, press.EVA, press.GROUND)
HELD = ("lshift", "rshift", "lctrl", "rctrl", "lalt", "ralt")
# Sections that are open wherever you are: chat, notices, invites.
ANYWHERE = {"default", "ui_notification", "stopwatch"}
# Of the interaction wheel only what one reaches from the game itself; the rest is inside its own menus.
CHOICE = {"pc_personal_thought", "pc_pit_inventory", "pc_pit_looting", "pc_pit_looting_toggle_view", "pc_pit_looting_toggle_weapon_attachments",
          "pc_pit_miningmode_actions", "pc_qs_weapons_pit_primary", "pc_qs_weapons_pit_secondary", "pc_qs_weapons_pit_sidearm", "pc_qs_grenades",
          "pc_qs_consumables"}
# What one knows a key for, when something else comes before it in every other way.
FIRST = {"attack1", "zoom", "sprint", "fixed_speed_increment", "fixed_speed_decrement", "pc_interaction_mode", "v_space_brake"}

# action=word, with 7Hills Link's own keys last. "~" is where a long word may be split over two lines.
_WORDS = """
v_emergency_exit=Emerg. exit|v_eject=Eject|v_view_look_behind=Look behind|v_cycle_industrial_mode=Industrial mode|v_toggle_refuel_mode=Refuel mode
v_toggle_scan_mode=Scan mode|v_toggle_mining_mode=Mining mode|v_toggle_salvage_mode=Salvage mode|v_toggle_quantum_mode=Quantum mode|v_toggle_missile_mode=Missile mode
v_toggle_guns_mode=Guns mode|v_toggle_flight_mode=Flight mode|v_set_mining_mode=Mining mode|v_set_salvage_mode=Salvage mode|v_set_refuel_mode=Refuel mode
v_set_scan_mode=Scan mode|v_set_quantum_mode=Quantum mode|v_set_missile_mode=Missile mode|v_set_guns_mode=Guns mode|v_set_flight_mode=Flight mode
v_operator_mode_cycle_forward=Next mode|v_operator_mode_cycle_back=Prev. mode|v_enter_remote_turret_1=Turret 1|v_enter_remote_turret_2=Turret 2|v_enter_remote_turret_3=Turret 3
v_light_amplification_toggle=Light amp.|v_light_amplification_on=Light amp. on|v_light_amplification_off=Light amp. off|v_self_destruct=Self destruct|v_flightready=Flight ready
v_toggle_all_doors=Doors|v_open_all_doors=Open doors|v_close_all_doors=Close doors|v_toggle_all_doorlocks=Lock doors|v_lock_all_doors=Lock doors|v_unlock_all_doors=Unlock doors
v_toggle_all_portlocks=Lock ports|v_lock_all_ports=Lock ports|v_unlock_all_ports=Unlock ports|v_cooler_throttle_up=Cooler +|v_cooler_throttle_down=Cooler −
v_mfd_interact_cycle_forwards_short=MFD forward|v_mfd_interact_cycle_backwards_short=MFD back|v_mfd_interact_cycle_forwards_long=MFD next page|v_mfd_interact_cycle_backwards_long=MFD prev. page
v_mfd_quick_action_repair_all=Self repair|v_view_cycle_fwd=Camera|v_view_mode=Camera orbit|v_view_zoom_in=Zoom in|v_view_zoom_out=Zoom out|v_view_freelook_mode=Freelook
v_view_yaw=Look|v_view_pitch=Look|v_view_yaw_mouse=Look|v_view_pitch_mouse=Look|v_view_yaw_left=Look left|v_view_yaw_right=Look right|v_view_pitch_up=Look up|v_view_pitch_down=Look down
v_view_dynamic_zoom_rel=Zoom|v_view_dynamic_zoom_abs=Zoom|v_view_dynamic_zoom_rel_in=Zoom in|v_view_dynamic_zoom_rel_out=Zoom out|v_view_dynamic_zoom_abs_toggle=Zoom
v_ads_toggle=Precision aim|v_ads_hold=Precision aim|v_ads_stable_max_zoom_hold=Full zoom|v_ads_cycle_tracking=Camera tracking
v_pitch=Pitch|v_yaw=Yaw|v_roll=Roll|v_pitch_mouse=Pitch|v_yaw_mouse=Yaw|v_pitch_up=Pitch up|v_pitch_down=Pitch down|v_yaw_left=Yaw left|v_yaw_right=Yaw right|v_roll_left=Roll left|v_roll_right=Roll right
v_toggle_relative_mouse_mode=Mouse mode|v_toggle_yaw_roll_swap=Swap yaw, roll|v_strafe_up=Strafe up|v_strafe_down=Strafe down|v_strafe_left=Strafe left|v_strafe_right=Strafe right
v_strafe_vertical=Strafe|v_strafe_lateral=Strafe|v_strafe_longitudinal=Throttle|v_strafe_longitudinal_invert=Throttle, invert|v_strafe_forward=Throttle +|v_strafe_back=Throttle −
v_ifcs_throttle_swap_mode=Cruise mode|v_ifcs_throttle_set_sticky=Cruise on|v_ifcs_throttle_set_normal=Cruise off|v_strafe_trim_set_long=Set trim|v_strafe_trim_set_short=Set trim
v_strafe_trim_set_100_long=Trim 100 %|v_strafe_trim_set_100_short=Trim 100 %|v_strafe_trim_set_50_long=Trim 50 %|v_strafe_trim_set_50_short=Trim 50 %|v_strafe_trim_reset_long=Release trim|v_strafe_trim_reset_short=Release trim
v_ifcs_vector_decoupling_toggle=Decouple|v_ifcs_vector_decoupling_on=Decouple|v_ifcs_vector_decoupling_off=Couple|v_afterburner=Boost|v_space_brake=Space brake|v_lock_rotation=Lock pitch and yaw
v_ifcs_speed_limiter_increment=Speed limit +|v_ifcs_speed_limiter_decrement=Speed limit −|v_ifcs_speed_limiter_up=Speed limit +|v_ifcs_speed_limiter_down=Speed limit −|v_ifcs_speed_limiter_rel=Speed limit
v_ifcs_speed_limiter_abs=Speed limit|v_ifcs_speed_limiter_toggle=Speed limiter|v_ifcs_speed_limiter_on=Limiter on|v_ifcs_speed_limiter_off=Limiter off
v_accel_range_increment=Accel. limit +|v_accel_range_decrement=Accel. limit −|v_accel_range_up=Accel. limit +|v_accel_range_down=Accel. limit −|v_accel_range_rel=Accel. limit|v_accel_range_abs=Accel. limit
v_ifcs_gsafe_on=G-safe on|v_ifcs_gsafe_off=G-safe off|v_ifcs_toggle_gforce_safety=G-safe|v_ifcs_toggle_esp=ESP|v_ifcs_esp_hold=ESP
v_toggle_landing_system=Landing gear|v_deploy_landing_system=Gear down|v_retract_landing_system=Gear up|v_vtol_toggle=VTOL|v_vtol_on=VTOL on|v_vtol_off=VTOL off
v_transform_cycle=Trans~form|v_transform_deploy=Expand|v_transform_retract=Retract|v_autoland=Autoland|v_atc_request=Request landing|v_atc_loading_area_request=Cargo loading
v_master_mode_cycle=Master mode|v_master_mode_cycle_long=Master mode|v_master_mode_set_nav=NAV mode|v_master_mode_set_scm=SCM mode|v_toggle_jump_request=Request jump
v_ifcs_gravity_compensation_toggle=Gravity comp.|v_ifcs_gravity_compensation_on=Gravity c. on|v_ifcs_gravity_compensation_off=Gravity c. off
v_ifcs_wind_compensation_toggle=Wind comp.|v_ifcs_wind_compensation_on=Wind c. on|v_ifcs_wind_compensation_off=Wind c. off
v_auto_precision_mode_toggle=Auto precision|v_auto_precision_mode_on=Precision on|v_auto_precision_mode_off=Precision off
v_ifcs_proximity_assist_toggle=Proximity assist|v_ifcs_proximity_assist_on=Proximity on|v_ifcs_proximity_assist_off=Proximity off
v_ifcs_stability_toggle=Stability|v_ifcs_stability_on=Stability on|v_ifcs_stability_off=Stability off|v_ifcs_command_toggle=IFCS command|v_ifcs_command_on=Command on|v_ifcs_command_off=Command off
v_ifcs_core_toggle=IFCS core|v_ifcs_core_on=IFCS core on|v_ifcs_core_off=IFCS core off|v_flight_advanced_hud_toggle=Advanced HUD|v_flight_advanced_hud_on=Adv. HUD on|v_flight_advanced_hud_off=Adv. HUD off
v_ifcs_reset_gmeter_max=Reset G meter|v_toggle_qdrive_engagement=Quantum drive|v_toggle_docking_request=Docking|v_dock_toggle_view=Docking camera
v_auto_targeting_toggle_long=Auto target|v_auto_targeting_toggle_short=Auto target|v_auto_targeting_enable_short=Auto tgt. on|v_auto_targeting_enable_long=Auto tgt. on|v_auto_targeting_disable_short=Auto tgt. off|v_auto_targeting_disable_long=Auto tgt. off
v_target_toggle_lock_index_1=Lock pin 1|v_target_toggle_lock_index_2=Lock pin 2|v_target_toggle_lock_index_3=Lock pin 3|v_target_toggle_pin_index_1=Pin target 1|v_target_toggle_pin_index_2=Pin target 2|v_target_toggle_pin_index_3=Pin target 3
v_target_toggle_pin_index_1_hold=Pin target 1|v_target_toggle_pin_index_2_hold=Pin target 2|v_target_toggle_pin_index_3_hold=Pin target 3|v_target_pin_selected=Pin target|v_target_unpin_selected=Unpin target
v_target_pin_selected_hold=Pin target|v_target_unpin_selected_hold=Unpin target|v_target_remove_all_pins=Remove pins|v_target_lock_selected=Lock target|v_target_unlock=Unlock target
v_look_ahead_enable=Look ahead|v_look_ahead_start_target_tracking=Target padlock|v_target_tracking_auto_zoom=Auto zoom|v_target_under_reticle=Under reticle
v_target_cycle_in_view_fwd=Target in view|v_target_cycle_in_view_back=Prev. in view|v_target_cycle_in_view_reset=Under reticle|v_target_cycle_pinned_fwd=Next pinned|v_target_cycle_pinned_back=Prev. pinned|v_target_cycle_pinned_reset=First pinned
v_target_cycle_attacker_fwd=Next attacker|v_target_cycle_attacker_back=Prev. attacker|v_target_cycle_attacker_reset=Nearest attacker|v_target_cycle_hostile_fwd=Next hostile|v_target_cycle_hostile_back=Prev. hostile|v_target_cycle_hostile_reset=Nearest hostile
v_target_cycle_friendly_fwd=Next friendly|v_target_cycle_friendly_back=Prev. friendly|v_target_cycle_friendly_reset=Nearest friendly|v_target_cycle_all_fwd=Next target|v_target_cycle_all_back=Prev. target|v_target_cycle_all_reset=Nearest of all
v_target_cycle_subitem_fwd=Sub-target|v_target_cycle_subitem_back=Prev. sub-target|v_target_cycle_subitem_reset=Main target|v_target_hail=Hail target|v_invoke_ping=Radar ping|v_scanning_trigger_scan=Scan
v_inc_scan_focus_level=Scan angle +|v_dec_scan_focus_level=Scan angle −|v_toggle_mining_laser_fire=Mining laser|v_toggle_mining_laser_type=Switch laser|v_increase_mining_throttle=Laser power +|v_decrease_mining_throttle=Laser power −
v_mining_throttle=Laser power|v_mining_use_consumable1=Mining module 1|v_mining_use_consumable2=Mining module 2|v_mining_use_consumable3=Mining module 3|v_mining_use_permanent_modifier=Laser mode|v_jettison_volatile_cargo=Jettison cargo
tractor_beam_vehicle_increase_distance=Tractor, farther|tractor_beam_vehicle_decrease_distance=Tractor, closer|v_salvage_toggle_fire_focused=Salvage beam|v_salvage_toggle_fire_left=Fire left head|v_salvage_toggle_fire_right=Fire right head
v_salvage_toggle_fire_fracture=Fire fracture|v_salvage_toggle_fire_disintegrate=Fire disinteg.|v_salvage_toggle_gimbal_mode=Salvage gimbal|v_salvage_reset_gimbal=Reset gimbal|v_salvage_beam_spacing_rel=Beam spacing|v_salvage_beam_spacing_abs=Beam spacing
v_salvage_increase_beam_spacing=Beam spacing +|v_salvage_decrease_beam_spacing=Beam spacing −|v_salvage_toggle_beam_spacing_axis=Beam axis|v_salvage_cycle_modifiers_focused=Salvage modifier|v_salvage_cycle_modifiers_left=Left modifier
v_salvage_cycle_modifiers_right=Right modifier|v_salvage_cycle_modifiers_structural=Struct. mode|v_salvage_focus_all_heads=All heads|v_salvage_focus_left=Left head|v_salvage_focus_right=Right head|v_salvage_focus_fracture=Fracture tool|v_salvage_focus_disintegrate=Disinteg. tool
v_salvage_nudge_up__left=Left head up|v_salvage_nudge_down__left=Left head down|v_salvage_nudge_left__left=Left head left|v_salvage_nudge_right__left=Left head right
v_salvage_nudge_up__right=Right head up|v_salvage_nudge_down__right=Right head down|v_salvage_nudge_left__right=Right head left|v_salvage_nudge_right__right=Right head right
v_weapon_gimbals_state_toggle=Lock gimbal|v_weapon_gimbals_state_set_locked=Lock gimbal|v_weapon_gimbals_state_set_unlocked=Unlock gimbal|v_weapon_gimbals_unlocked_cycle_source=Gimbal source
v_weapon_aim_type_cycle=Aim mode|v_weapon_aim_type_set_pip_aiming=PIP aiming|v_weapon_aim_type_set_painting=Painting|v_weapon_aim_type_set_auto=Auto aim|v_weapon_staggered_fire_toggle=Stagger fire|v_weapon_staggered_fire_on=Stagger on|v_weapon_staggered_fire_off=Stagger off
v_weapon_suppress_aim_assists_hold=No aim assist|v_weapon_pip_toggle_lead_lag=Lead or lag|v_weapon_pip_set_lag=Lag PIP|v_weapon_pip_set_lead=Lead PIP|v_weapon_pip_combination_type_toggle=PIP type|v_weapon_pip_combination_type_set_single=PIP per weapon
v_weapon_pip_combination_type_set_combined_weapon_group=PIP per type|v_weapon_pip_prec_line_toggle=PIP lines|v_weapon_pip_prec_line_on=PIP lines on|v_weapon_pip_prec_line_off=PIP lines off|v_weapon_pip_fade_toggle=PIP fading
v_weapon_pip_fade_on=PIP fade on|v_weapon_pip_fade_off=PIP fade off|v_weapon_ui_scale_toggle=Gunnery zoom|v_weapon_ui_scale_on=G. zoom on|v_weapon_ui_scale_off=G. zoom off
v_weapon_convergence_distance_rel=Converge|v_weapon_convergence_distance_abs=Converge|v_weapon_convergence_distance_rel_increase=Converge farther|v_weapon_convergence_distance_rel_decrease=Converge closer|v_weapon_convergence_distance_set_default=Converge reset
v_weapon_preset_attack=Fire guns|v_weapon_preset_fire_guns0=Fire group 1|v_weapon_preset_fire_guns1=Fire group 2|v_weapon_preset_fire_guns2=Fire group 3|v_weapon_preset_fire_guns3=Fire group 4
v_weapon_preset_guns0=Preset 1|v_weapon_preset_guns1=Preset 2|v_weapon_preset_guns2=Preset 3|v_weapon_preset_guns3=Preset 4|v_weapon_preset_next=Next preset|v_weapon_preset_prev=Prev. preset|v_weapon_preset_next_overflow=Next preset|v_weapon_preset_prev_overflow=Prev. preset
v_weapon_preset_emp=EMP|v_weapon_preset_qid_jammer=Quantum jammer|v_weapon_preset_qid_pulse=Quantum snare|v_weapon_preset_qid=QIDs|v_weapon_toggle_launch_missile=Launch missile|v_weapon_launch_missile=Launch missile
v_weapon_cycle_missile_fwd=Next missile|v_weapon_cycle_missile_back=Prev. missile|v_weapon_increase_max_missiles=Missiles +|v_weapon_decrease_max_missiles=Missiles −|v_weapon_reset_max_missiles=Reset missiles
v_weapon_bombing_toggle_desired_impact_point=Bomb impact|v_weapon_bombing_toggle_desired_impact_point_hold=Bomb impact|v_weapon_bombing_hud_range_increase=Bomb range +|v_weapon_bombing_hud_range_decrease=Bomb range −|v_weapon_bombing_hud_range_reset=Reset range
v_weapon_launch_missile_cinematic=Missile camera|v_weapon_launch_missile_cinematic_hold=Missile camera|v_weapon_countermeasure_decoy_launch=Launch decoy|v_weapon_countermeasure_decoy_launch_panic=Panic decoy
v_weapon_countermeasure_decoy_burst_increase=Decoy burst +|v_weapon_countermeasure_decoy_burst_decrease=Decoy burst −|v_weapon_countermeasure_noise_launch=Launch noise
v_shield_raise_level_forward=Shield front|v_shield_raise_level_back=Shield back|v_shield_raise_level_left=Shield left|v_shield_raise_level_right=Shield right|v_shield_raise_level_up=Shield top|v_shield_raise_level_down=Shield bottom|v_shield_reset_level=Reset shields
v_power_toggle=All power|v_power_toggle_thrusters=Thrust|v_power_toggle_shields=Shields|v_power_toggle_weapons=Weapons|v_power_throttle_down=Power −|v_power_throttle_min=Power min|v_power_throttle_up=Power +|v_power_throttle_max=Power max
v_power_set_on=Power on|v_power_set_off=Power off|v_power_set_thrusters_on=Thrust on|v_power_set_thrusters_off=Thrust off|v_power_set_shields_on=Shields on|v_power_set_shields_off=Shields off|v_power_set_weapons_on=Weapons on|v_power_set_weapons_off=Weapons off
v_engineering_assignment_engine_increase=Engine +|v_engineering_assignment_engine_decrease=Engine −|v_engineering_assignment_engine_max=Engines max|v_engineering_assignment_engine_min=Engines min
v_engineering_assignment_shields_increase=Shield +|v_engineering_assignment_shields_decrease=Shield −|v_engineering_assignment_shields_max=Shields max|v_engineering_assignment_shields_min=Shields min
v_engineering_assignment_weapons_increase=Guns +|v_engineering_assignment_weapons_decrease=Guns −|v_engineering_assignment_weapons_max=Weapons max|v_engineering_assignment_weapons_min=Weapons min|v_engineering_assignment_reset=Reset
mobiglas=mobiGlas|v_hud_open_scoreboard=Scores|pl_hud_open_scoreboard=Scores|v_starmap=Map|v_cycle_pitch_ladder_mode=Pitch ladder|visor_wipe=Wipe visor|v_lights=Lights|v_lights_on=Lights on|v_lights_off=Lights off
moveleft=Left|moveright=Right|moveforward=Forward|moveback=Back|jump=Jump|jump_hold=Jump thrusters|jump_release=Jump thrusters|crouch=Crouch|prone=Prone|sprint=Sprint|walk=Walk|leanleft=Lean left|leanright=Lean right|ledgegrab=Climb
attack1=Fire|attackSecondary=Second fire|melee_AttackLightLeft=Punch left|melee_AttackLightRight=Punch right|melee_AttackHeavyLeft=Heavy left|melee_AttackHeavyRight=Heavy right|melee_block=Block|melee_AttackSyringeStab=Inject other
melee_dodgeLeft=Dodge left|melee_dodgeRight=Dodge right|melee_dodgeBack=Dodge back|weapon_melee=Melee|takedown_nonLethal=Takedown|throw_overhand=Throw over|throw_underhand=Throw under|zoom=Aim|interact_with_scope=Scope|toggle_lowered=Weapon stance
select_primary_pit=Primary|select_secondary_pit=Second~ary|select_sidearm_pit=Sidearm|select_meleeweapon_pit=Melee|select_gadget_pit=Gadget|selectUnarmedCombat=Unarmed|nextweapon=Next weapon|prevweapon=Prev. weapon
reload=Reload|reloadSecondary=Reload second|ammoRepool=Repool ammo|holster=Holster|drop=Drop|inspect=Inspect|customize=Custom~ize|stabilize=Hold breath|weapon_auxiliary_action=Under~barrel|weapon_change_firemode=Fire mode
weapon_zeroing_decrease=Zeroing −|weapon_zeroing_increase=Zeroing +|fixed_speed_increment=Speed +|fixed_speed_decrement=Speed −|toggleHelmetState=Default speed +|downedRevivalRequest=Request rescue|toggle_flashlight=Flash~light
toggleEquipHelmet=Helmet|toggleAttachHelmet=Helmet|thirdperson=Camera|free_thirdperson_camera=Free view|zoom_out=Zoom out|zoom_in=Zoom in|consume=Eat, drink|port_modification_select=Change part|force_respawn=Respawn|ship_recall=Recall vehicle|dismiss_corpse_marker=Clear marker
prone_rollleft=Roll left|prone_rollright=Roll right|tractor_beam_increase_distance=Tractor, farther|tractor_beam_decrease_distance=Tractor, closer|incapacitatedRespawn=Regene~rate|weapon_change_mining_throttle=Mining power
eva_view_yaw_mouse=Look|eva_view_pitch_mouse=Look|eva_view_yaw=Look|eva_view_pitch=Look|eva_view_yaw_left=Look left|eva_view_yaw_right=Look right|eva_view_pitch_up=Look up|eva_view_pitch_down=Look down|eva_roll=Roll|eva_roll_left=Roll left|eva_roll_right=Roll right
eva_strafe_up=Up|eva_strafe_down=Down|eva_strafe_left=Left|eva_strafe_right=Right|eva_strafe_forward=Forward|eva_strafe_back=Back|eva_strafe_vertical=Up, down|eva_strafe_lateral=Left, right|eva_strafe_longitudinal=Forward, back
eva_brake=Brake|eva_boost=Boost|eva_toggle_headlook_mode=Freelook|zgt_launch=Launch off|zgt_detach=Let go|zgt_roll_left=Roll left|zgt_roll_right=Roll right
v_horn=Horn|v_move=Drive|v_move_forward=Drive forward|v_move_back=Drive back|v_brake=Brake|v_boost=Boost|v_mgv_switch_brake_on_idle=Auto brake
turret_pitch_mouse=Pitch|turret_yaw_mouse=Yaw|turret_pitch=Pitch|turret_yaw=Yaw|turret_pitch_up=Pitch up|turret_pitch_down=Pitch down|turret_yaw_left=Yaw left|turret_yaw_right=Yaw right|turret_toggle_mouse_mode=Mouse mode|turret_mouse_mode_cycle=Mouse mode
turret_mouse_mode_set_vjoy=Mouse: VJoy|turret_mouse_mode_set_1to1=Mouse: relative|turret_mouse_mode_set_pointer=Mouse: pointer|turret_remote_exit=Leave turret|turret_gyromode=Gyro|turret_recenter=Recenter|turret_esp_toggle=ESP|turret_esp_hold=ESP
turret_limiter_toggle=Speed limiter|turret_limiter_rel=Turret speed|turret_limiter_abs=Turret speed|turret_limiter_rel_increase=Turret speed +|turret_limiter_rel_decrease=Turret speed −|turret_change_position=Change position|turret_remote_cycle_next=Next turret|turret_remote_cycle_prev=Prev. turret
hmd_toggle=VR on or off|hmd_recenter=Recenter VR|hmd_theater_mode_toggle=VR theater|hmd_theater_screen_move=Move theater|hmd_lens_display_toggle=VR visor|headtrack_enabled=Head tracking|headtrack_hold=Head tracking|headtrack_camera_enabled=Head tr. camera
headtrack_recenter_device=Recenter head|foip_pushtotalk=Push to talk|foip_pushtotalk_proximity=Talk nearby|foip_viewownplayer=Selfie cam|foip_recalibrate=Recal. face|foip_cyclechannel=Voice channel
stopwatch_trigger=Stop~watch|stopwatch_reset=Reset watch|pl_exit=Exit seat|notification_accept=Accept|notification_decline=Decline|toggle_contact=Comms|toggle_chat=Chat|cycle_chat_lobby=Chat lobby|focus_on_chat_textinput=Write in chat|ui_notification_accept=Accept invite|ui_notification_decline=Reject invite|ui_notification_ignore=Ignore invite|respawn=Respawn
pc_interaction_mode=Interact|pc_personal_thought=Inner thought|pc_pit_inventory=Inventory|pc_pit_looting=Loot|pc_pit_looting_toggle_view=Loot view|pc_pit_looting_toggle_weapon_attachments=Attach~ments|pc_pit_miningmode_actions=Mining actions
pc_qs_weapons_pit_primary=Weapon wheel|pc_qs_weapons_pit_secondary=Weapon wheel|pc_qs_weapons_pit_sidearm=Weapon wheel|pc_qs_grenades=Throw wheel|pc_qs_consumables=Food wheel
active:talk=Talk|active:next=Next channel|active:prev=Prev. channel|event:all=Talk to squads|ai:talk=Talk to AI|comms:mute=Mute|comms:down=Comms −|comms:up=Comms +
"""
WORDS = {k: v.replace("~", "\u00ad") for k, _, v in (pair.partition("=") for line in _WORDS.split("\n") for pair in line.split("|") if pair)}

# For an action that is not in the list: the game's own name with what says least taken out.
_CUT = [(re.compile(p, re.IGNORECASE), r) for p, r in (
    (r"\[[^\]]*\]\s*", ""), (r"\s*\([^()]*\)\s*$", ""), (r"^mfd - (?:select|set page|movement|quick action) - (?:mfd )?", "MFD "),
    (r"^weapon presets - ", ""), (r"^ifcs - ", ""), (r"\s+-\s+(?:toggle(?: on ?/ ?off)?|on ?/ ?off)$", ""), (r"\s+toggle$", ""), (r"^(?:toggle|cycle|set)\s+", ""),
    (r"\s+-\s+(?:enable|on)$", " on"), (r"\s+-\s+(?:disable|off)$", " off"), (r"^enable\s+(.+)$", r"\1 on"), (r"^disable\s+(.+)$", r"\1 off"),
    (r"\s+-\s+increase$", " +"), (r"\s+-\s+decrease$", " −"), (r"^increase\s+(.+)$", r"\1 +"), (r"^decrease\s+(.+)$", r"\1 −"),
    (r"\bprevious\b", "Prev."), (r"\b(?:operator|selected|manual)\s+", ""), (r"\s+-\s+pit category$", ""), (r"\s+-\s+", " "))]


def word(action: str, label: str) -> str:
    """One or two words for a key."""
    if action in WORDS:
        return WORDS[action]
    text = layout.clean(label)
    for cut, to in _CUT:
        text = cut.sub(to, text).strip() or text
    text = text[:1].upper() + text[1:]
    return "Emote: " + text.lower() if action.startswith("emote_") else text


def places(actionmap: str, action: str, mine: bool = False) -> list[str]:
    """Where an action answers. Nowhere: the spectator's and the film maker's cameras, and the menus. What the player has
    bound there all the same is shown everywhere, or its key would look free."""
    if action == "respawn":
        return [press.FOOT]
    if action == "pl_exit":
        return [press.SEAT, press.TURRET, press.GROUND]
    at = press.PLACE.get(actionmap)
    if actionmap in ANYWHERE or action == "pc_interaction_mode" or at == press.EVERYWHERE:
        return list(PLACES)
    if actionmap == "player_choice" and action in CHOICE:
        return [press.FOOT]
    if at == press.SEAT:
        return [press.SEAT, press.TURRET] if actionmap in press.IN_TURRET else [press.SEAT]
    return [at] if at else list(PLACES) if mine else []


def split(inp: str) -> tuple[list[str], str]:
    """"f5+lalt" and "lalt+f5" -> (["lalt"], "f5"): what is held, in one order, and the key."""
    parts = [p for p in str(inp or "").lower().split("+") if p]
    keys = [p for p in parts if p not in HELD]
    if not keys:                    # Left Shift by itself, or two of them: the last one is the key
        return sorted(parts[:-1], key=HELD.index), parts[-1] if parts else ""
    held = sorted((p for p in parts if p in HELD), key=HELD.index)
    return [*held, *keys[:-1]], keys[-1]


def joined(inp: str) -> str:
    """The same keys always written the same way: "f5+lalt" -> "lalt+f5"."""
    held, key = split(inp)
    return "+".join([*held, key])


MOUSE = ("mouse", "mwheel", "maxis")


def on_mouse(inp: str) -> bool:
    return any(k.startswith(MOUSE) for k in str(inp or "").lower().split("+"))


def spot(raw: str) -> str:
    """"kb1_mouse4" and "mo1_mouse4" -> "km_mouse4". To the game the keyboard and the mouse are one device: it writes a mouse
    button with either, by which of the two the action has in its own list."""
    dev, _, key = str(raw or "").lower().partition("_")
    return "km_" + joined(key) if dev[:2] in ("kb", "mo") else str(raw or "").lower()


def written(raw: str, lines: dict, entry: dict | None, actionmap: str, action: str) -> str:
    """A key or a mouse button as the game would write it for this action, so that it takes the place of what the action has there
    and does not come beside it. By the player's own line (lines: guard.rebinds) when there is one. Without one a mouse button
    goes by the game's list, and a key is "kb1_" as before."""
    dev, _, key = str(raw or "").partition("_")
    if dev[:2].lower() not in ("kb", "mo") or not key.strip():
        return raw
    own = [d for d in ("kb", "mo") if ((lines.get((actionmap, action, d)) or ("",))[0] or "").partition("_")[2].strip()]
    mine = own or [d for d in ("kb", "mo") if (actionmap, action, d) in lines]
    has = [d for d in ("kb", "mo") if (((entry or {}).get("defaults") or {}).get(d) or "").strip()]
    to = mine[0] if mine else has[0] if has and on_mouse(key) else "kb"
    return f"{to}1_{key}"


def face(row: dict) -> dict:
    """What the drawing needs of a line from bindlist.bound() that is on a key or a mouse button."""
    m, a = row["map"], row["action"]
    held, key = split(row["input"])
    at = list(PLACES) if row["src"] == "link" else places(m, a, row["src"] == "mine")
    everywhere = len(at) == len(PLACES)
    text = word(a or row["key"], row["label"])
    if key == "maxis_z":            # the wheel as an axis: one line for both ways, so it is neither more nor less
        text = re.sub(r" [+−]$", "", text)
    return {"at": at, "held": "+".join(held), "cap": key, "word": text, "mode": press.OPERATOR.get(m, ""),
            "rank": -1 if a in FIRST else 3 if a == "respawn" else 2 if everywhere else 1 if a.startswith("v_view_") else 0}
