extends SceneTree
## Build-time check for Pop Spire Stamps in standard Godot 4.5.1 (headless, no game).
##   stage <report.json>        : scripts/stamps staged under res://PopSpireStamps/
##   pck <file.pck> <report.json>: same checks after mounting only the built PCK
## Parses every runtime script, loads the stamp library exactly as the game will, and reports
## each slot's native drawing cost at the configured size.

const RUNTIME := ["stamp_overlay.gd", "wheel_math.gd", "stamp_library.gd", "settings.gd", "native_map_drawing.gd"]

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() < 2:
		quit(2)
		return
	var report_path: String = args[args.size() - 1]
	if args[0] == "pck":
		if args.size() != 3 or not ProjectSettings.load_resource_pack(args[1], false):
			quit(2)
			return
	elif args[0] != "stage":
		quit(2)
		return
	var report := {"mode": args[0], "scripts": {}, "slots": [], "errors": [], "settings": {}}
	var ok := true
	for name: String in RUNTIME:
		var script := load("res://PopSpireStamps/runtime/" + name) as GDScript
		var parsed := script != null and script.can_instantiate()
		report.scripts[name] = parsed
		ok = ok and parsed
	if ok:
		var settings_script: GDScript = load("res://PopSpireStamps/runtime/settings.gd")
		var library: GDScript = load("res://PopSpireStamps/runtime/stamp_library.gd")
		var wheel: GDScript = load("res://PopSpireStamps/runtime/wheel_math.gd")
		var checked: Dictionary = settings_script.validate(JSON.parse_string(FileAccess.get_file_as_string("res://PopSpireStamps/config/settings.json")))
		report.settings = checked
		ok = ok and checked.ok
		var loaded: Dictionary = library.load_library()
		report.errors = loaded.errors
		var half: float = (checked.values.StampSize if checked.ok else 140.0) * 0.5
		var step: float = checked.values.MinPointStep if checked.ok else 1.5
		for slot in loaded.slots.size():
			var stamp: Variant = loaded.slots[slot]
			if stamp == null:
				report.slots.append({"slot": slot, "ok": false})
				continue
			var placed: Array = wheel.place_strokes(stamp.strokes, Vector2(960, 1620), half, step)
			report.slots.append({"slot": slot, "ok": true, "id": stamp.id, "strokes": stamp.strokes.size(),
				"points": stamp.points, "icon": stamp.icon != null,
				"placed_points": placed.reduce(func(total, s): return total + s.size(), 0),
				"native_events": wheel.event_count(placed)})
	report.ok = ok
	var file := FileAccess.open(report_path, FileAccess.WRITE)
	if file == null:
		quit(2)
		return
	file.store_string(JSON.stringify(report, "  "))
	file.close()
	print("PSS_CHECK_COMPLETE ok=", ok)
	quit(0 if ok else 1)
