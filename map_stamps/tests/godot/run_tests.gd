extends SceneTree
## Headless logic tests for the Pop Spire Stamps runtime (standard Godot 4.5.1, no game).
## Run through map_stamps/tests/run_godot_tests.py, which stages this project:
##   res://PopSpireStamps/runtime/*.gd   (the runtime under test)
##   res://PopSpireStamps/stamps/...      (the real stamps)
##   res://fixtures/...                   (broken stamps, settings cases)
## Writes a JSON report to the path given after "--".

var WheelMath: GDScript
var Library: GDScript
var Settings: GDScript
var failures: Array[String] = []
var passed := 0

func _initialize() -> void:
	_run.call_deferred()

func check(condition: bool, label: String) -> void:
	if condition:
		passed += 1
	else:
		failures.append(label)

func _run() -> void:
	WheelMath = load("res://PopSpireStamps/runtime/wheel_math.gd")
	Library = load("res://PopSpireStamps/runtime/stamp_library.gd")
	Settings = load("res://PopSpireStamps/runtime/settings.gd")
	var parsed := {}
	for name in ["stamp_overlay.gd", "wheel_math.gd", "stamp_library.gd", "settings.gd", "native_map_drawing.gd"]:
		var script := load("res://PopSpireStamps/runtime/" + name) as GDScript
		parsed[name] = script != null and script.can_instantiate()
		check(parsed[name], "parse " + name)
	if WheelMath != null and Library != null and Settings != null:
		test_slots()
		test_knob_and_spring()
		test_placement()
		test_library_real()
		test_library_broken()
		test_settings()
		test_trigger()
		test_native_adapter_without_game()
	var report := {"passed": passed, "failed": failures.size(), "failures": failures, "parsed": parsed,
		"engine": Engine.get_version_info().get("string", "")}
	var file := FileAccess.open(OS.get_cmdline_user_args()[0], FileAccess.WRITE)
	file.store_string(JSON.stringify(report, "  "))
	file.close()
	print("PSS_TESTS passed=", passed, " failed=", failures.size())
	quit(0 if failures.is_empty() else 1)

func test_slots() -> void:
	var r := 100.0
	var dz := 26.0
	# Six piece centres: 0 up, then clockwise (y grows downwards on screen).
	var expected := {0: Vector2(0, -r), 1: Vector2(r * 0.866, -r * 0.5), 2: Vector2(r * 0.866, r * 0.5),
		3: Vector2(0, r), 4: Vector2(-r * 0.866, r * 0.5), 5: Vector2(-r * 0.866, -r * 0.5)}
	for slot: int in expected:
		check(WheelMath.slot_for_offset(expected[slot], dz) == slot, "centre of slot %d" % slot)
		var d: Vector2 = WheelMath.slot_direction(slot)
		check(d.distance_to(expected[slot] / r) < 0.01, "direction of slot %d" % slot)
	# Boundaries at +-30 degrees around straight up.
	check(WheelMath.slot_for_offset(Vector2(sin(deg_to_rad(29.0)), -cos(deg_to_rad(29.0))) * r, dz) == 0, "29deg is slot 0")
	check(WheelMath.slot_for_offset(Vector2(sin(deg_to_rad(31.0)), -cos(deg_to_rad(31.0))) * r, dz) == 1, "31deg is slot 1")
	check(WheelMath.slot_for_offset(Vector2(sin(deg_to_rad(-29.0)), -cos(deg_to_rad(-29.0))) * r, dz) == 0, "-29deg is slot 0")
	check(WheelMath.slot_for_offset(Vector2(sin(deg_to_rad(-31.0)), -cos(deg_to_rad(-31.0))) * r, dz) == 5, "-31deg is slot 5")
	check(WheelMath.slot_for_offset(Vector2(sin(deg_to_rad(179.0)), -cos(deg_to_rad(179.0))) * r, dz) == 3, "179deg is slot 3")
	# Dead zone and invalid input.
	check(WheelMath.slot_for_offset(Vector2(10, 10), dz) == -1, "inside dead zone")
	check(WheelMath.slot_for_offset(Vector2(0, -25.9), dz) == -1, "just inside dead zone")
	check(WheelMath.slot_for_offset(Vector2(0, -26.1), dz) == 0, "just outside dead zone")
	check(WheelMath.slot_for_offset(Vector2(NAN, 5), dz) == -1, "NaN is cancel")
	# Every angle maps into 0..5.
	var ok := true
	for i in 720:
		var a := deg_to_rad(i * 0.5)
		var s: int = WheelMath.slot_for_offset(Vector2(sin(a), -cos(a)) * 80.0, dz)
		ok = ok and s >= 0 and s < 6
	check(ok, "all angles map to a slot")

func test_knob_and_spring() -> void:
	check(WheelMath.knob_target(Vector2(300, 0), 120).is_equal_approx(Vector2(120, 0)), "knob target clamped to ring")
	check(WheelMath.knob_target(Vector2(30, 40), 120).is_equal_approx(Vector2(30, 40)), "knob target inside ring")
	var pos := Vector2.ZERO
	var vel := Vector2.ZERO
	var inside := true
	for i in 120:
		var step: Array = WheelMath.spring_step(pos, vel, Vector2(100, -40), 1.0 / 60.0, 119.0)
		pos = step[0]
		vel = step[1]
		inside = inside and pos.length() <= 119.0001
	check(pos.distance_to(Vector2(100, -40)) < 1.0, "spring converges on target (%s)" % pos)
	check(inside, "spring never leaves the ring")
	var big: Array = WheelMath.spring_step(Vector2.ZERO, Vector2.ZERO, Vector2(119, 0), 5.0, 119.0)
	check(big[0].is_finite() and big[0].length() <= 119.0001, "long frame stays bounded")

func test_placement() -> void:
	var area := Rect2(0, 0, 1920, 3240)
	check(WheelMath.fit_center(Vector2(960, 1600), 70, area) == Vector2(960, 1600), "centre kept when inside")
	var fitted: Vector2 = WheelMath.fit_center(Vector2(10, 3239), 70, area)
	check(fitted.x >= 76 and fitted.y <= 3240 - 76, "centre pulled inside the drawing area")
	var strokes: Array = [PackedVector2Array([Vector2(-1, 0), Vector2(-0.999, 0), Vector2(0, 0), Vector2(1, 0)])]
	var placed: Array = WheelMath.place_strokes(strokes, Vector2(500, 500), 70, 1.5)
	check(placed.size() == 1 and placed[0].size() == 3, "near-duplicate point merged (%s)" % [placed])
	check(placed[0][0] == Vector2(430, 500) and placed[0][2] == Vector2(570, 500), "scaled about the centre")
	var tail: Array = WheelMath.place_strokes([PackedVector2Array([Vector2(0, 0), Vector2(0.5, 0), Vector2(0.505, 0)])], Vector2.ZERO, 100, 1.5)
	check(tail[0][tail[0].size() - 1].is_equal_approx(Vector2(50.5, 0)), "stroke end point kept")
	check(WheelMath.event_count(placed) == 4, "events = points + strokes")

func test_library_real() -> void:
	var loaded: Dictionary = Library.load_library("res://PopSpireStamps/stamps")
	check(loaded.errors.is_empty(), "real stamps load without errors %s" % [loaded.errors])
	var ids := ["maru", "oni", "boss", "hatena", "oko", "heart"]
	for slot in 6:
		var stamp: Variant = loaded.slots[slot]
		check(stamp != null and stamp.id == ids[slot], "real slot %d is %s" % [slot, ids[slot]])
		if stamp != null:
			check(stamp.icon != null and stamp.icon.get_width() == 256, "real icon %s" % ids[slot])
			check(stamp.strokes.size() <= Library.MAX_STROKES and stamp.points <= Library.MAX_POINTS, "real budget %s" % ids[slot])

func test_library_broken() -> void:
	var loaded: Dictionary = Library.load_library("res://fixtures/broken")
	var slots: Array = loaded.slots
	check(slots[0] != null and slots[0].icon != null, "valid stamp with valid icon kept")
	check(slots[1] == null, "wrong schema disables only its slot")
	check(slots[2] == null, "out-of-range point disables only its slot")
	check(slots[3] == null, "missing file disables only its slot")
	check(slots[4] != null and slots[4].icon == null, "corrupt icon keeps the stamp without icon")
	check(slots[5] == null, "too many strokes disables only its slot")
	check(loaded.errors.size() >= 5, "reasons recorded (%d)" % loaded.errors.size())
	var missing: Dictionary = Library.load_library("res://fixtures/does-not-exist")
	check(missing.slots.size() == 6 and missing.slots.all(func(s): return s == null), "missing manifest disables all slots")
	check(not missing.errors.is_empty(), "missing manifest reported")
	var bad_manifest: Dictionary = Library.validate_manifest({"schema": 1, "stamps": [{"id": "maru", "file": "../x.json", "slot": 0}, {"id": "Bad", "file": "Bad.json", "slot": 1}, {"id": "oni", "file": "oni.json", "slot": 9}]})
	check(bad_manifest.entries.is_empty() and bad_manifest.errors.size() == 3, "manifest paths, ids and slots validated")

func test_settings() -> void:
	var cases: Variant = JSON.parse_string(FileAccess.get_file_as_string("res://fixtures/settings_cases.json"))
	for case: Dictionary in cases:
		var checked: Dictionary = Settings.validate(case.data)
		check(checked.ok == case.ok, "settings case: %s (%s)" % [case.name, checked.error])
	var defaults: Dictionary = Settings.validate({}).values
	check(defaults.StampSize == 140.0 and defaults.TriggerKey == "Alt", "default size and key")

func test_trigger() -> void:
	var alt := InputEventKey.new()
	alt.keycode = KEY_ALT
	alt.pressed = true
	alt.alt_pressed = true
	check(Settings.is_trigger(alt, "Alt"), "Alt matches Alt")
	check(not Settings.has_foreign_modifiers(alt, "Alt"), "Alt alone has no foreign modifiers")
	alt.location = KEY_LOCATION_RIGHT
	check(Settings.is_trigger(alt, "RightAlt") and not Settings.is_trigger(alt, "LeftAlt"), "right Alt location")
	alt.ctrl_pressed = true
	check(Settings.has_foreign_modifiers(alt, "Alt"), "Ctrl+Alt (AltGr) is not the trigger")
	var g := InputEventKey.new()
	g.keycode = KEY_G
	check(Settings.is_trigger(g, "G") and not Settings.is_trigger(g, "Alt"), "letter trigger")
	g.alt_pressed = true
	check(Settings.has_foreign_modifiers(g, "G"), "Alt+G is not the G trigger")

func test_native_adapter_without_game() -> void:
	# Outside the game the C# drawing input does not exist: the adapter must refuse, not crash.
	var adapter_script: GDScript = load("res://PopSpireStamps/runtime/native_map_drawing.gd")
	var fake := Control.new()
	var adapter: RefCounted = adapter_script.new(fake)
	check(not adapter.is_ready() and not adapter.error.is_empty(), "adapter refuses a non-game node (%s)" % adapter.error)
	adapter.dispose()
	fake.free()
