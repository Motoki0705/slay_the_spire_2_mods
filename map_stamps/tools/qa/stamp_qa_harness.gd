extends SceneTree
## Isolated QA harness for Pop Spire Stamps (Issue #68).
##
## Runs the original main scene of an *isolated copy* of the owned game. It refuses to start
## unless user:// is the task-specific QA directory and the game's offline platform option is
## present. Commands arrive as complete JSON files (see tools/runtime/send_command.py).
## Coordinates in commands are canvas coordinates of the 1920x1080 base viewport; the harness
## converts them to window pixels for warp/parse so the stretch transform stays consistent.

var control_dir := ""
var output_dir := ""
var main_game: Node

func _initialize() -> void:
	call_deferred("_start")

func _start() -> void:
	var actual := OS.get_user_data_dir().replace("\\", "/").to_lower()
	var expected := OS.get_environment("PSS_QA_USERDIR").replace("\\", "/").to_lower()
	if expected.is_empty() or actual != expected or "popspirestampsqa" not in actual:
		push_error("PSS QA requires the isolated user directory")
		quit(2)
		return
	if "--force-steam=off" not in OS.get_cmdline_args():
		push_error("PSS QA requires the existing game's offline platform option")
		quit(2)
		return
	control_dir = OS.get_environment("PSS_QA_CONTROL_DIR")
	output_dir = OS.get_environment("PSS_QA_OUTPUT_DIR")
	if control_dir.is_empty() or output_dir.is_empty():
		quit(2)
		return
	DirAccess.make_dir_recursive_absolute(control_dir.path_join("commands"))
	DirAccess.make_dir_recursive_absolute(control_dir.path_join("results"))
	DirAccess.make_dir_recursive_absolute(output_dir)
	var main_path := str(ProjectSettings.get_setting("application/run/main_scene"))
	var scene := load(main_path) as PackedScene
	if scene == null:
		push_error("PSS QA cannot instantiate the original main scene")
		quit(2)
		return
	main_game = scene.instantiate()
	root.add_child(main_game)
	current_scene = main_game
	_write_result("harness-ready", {"ok": true, "isolated": true, "user_dir": actual, "main_scene": main_path, "game_process_id": OS.get_process_id()})
	print("PSS_QA_HARNESS_READY")
	_poll()

func _poll() -> void:
	var commands := control_dir.path_join("commands")
	while is_instance_valid(main_game):
		var files := DirAccess.get_files_at(commands)
		files.sort()
		for filename in files:
			if not filename.ends_with(".json"):
				continue
			var path := commands.path_join(filename)
			var data: Variant = JSON.parse_string(FileAccess.get_file_as_string(path))
			var response: Dictionary
			if not data is Dictionary:
				response = {"ok": false, "error": "Invalid command JSON"}
			else:
				response = await _execute(data)
			DirAccess.rename_absolute(path, path + ".done")
			_write_result(filename.get_basename(), response)
		await create_timer(0.1).timeout

# ---------------------------------------------------------------- helpers

func _canvas_to_window(point: Vector2) -> Vector2:
	return root.get_final_transform() * point

func _map_screen() -> Control:
	return _find_by_script(root, "NMapScreen.cs") as Control

func _overlay() -> Node:
	var screen := _map_screen()
	if screen == null:
		return null
	return screen.get_node_or_null("PopSpireStampsOverlay")

func _find_by_script(node: Node, suffix: String) -> Node:
	var script: Script = node.get_script() as Script
	if script != null and script.resource_path.ends_with(suffix):
		return node
	for child in node.get_children():
		var found := _find_by_script(child, suffix)
		if found != null:
			return found
	return null

func _vec(v: Vector2) -> Array:
	return [snappedf(v.x, 0.01), snappedf(v.y, 0.01)]

func _move(point: Vector2, buttons := 0) -> void:
	var window_point := _canvas_to_window(point)
	Input.warp_mouse(window_point)
	var motion := InputEventMouseMotion.new()
	motion.position = window_point
	motion.global_position = window_point
	motion.relative = window_point - _canvas_to_window(root.get_mouse_position())
	motion.button_mask = buttons
	Input.parse_input_event(motion)
	await process_frame
	await process_frame

func _button(point: Vector2, pressed: bool, index := MOUSE_BUTTON_LEFT) -> void:
	var window_point := _canvas_to_window(point)
	var event := InputEventMouseButton.new()
	event.button_index = index
	event.button_mask = (1 << (index - 1)) if pressed else 0
	event.position = window_point
	event.global_position = window_point
	event.pressed = pressed
	Input.parse_input_event(event)
	await process_frame
	await process_frame

func _key_event(keycode: Key, pressed: bool, echo := false) -> void:
	var event := InputEventKey.new()
	event.keycode = keycode
	event.physical_keycode = keycode
	event.pressed = pressed
	event.echo = echo
	if keycode == KEY_ALT:
		event.alt_pressed = pressed
	else:
		event.alt_pressed = Input.is_key_pressed(KEY_ALT)
	Input.parse_input_event(event)

const KEYS := {"escape": KEY_ESCAPE, "enter": KEY_ENTER, "space": KEY_SPACE, "tab": KEY_TAB,
	"alt": KEY_ALT, "ctrl": KEY_CTRL, "shift": KEY_SHIFT, "e": KEY_E, "m": KEY_M, "v": KEY_V,
	"f4": KEY_F4, "a": KEY_A}

# ---------------------------------------------------------------- commands

func _execute(command: Dictionary) -> Dictionary:
	match str(command.get("op", "")):
		"status":
			var focus := root.gui_get_focus_owner()
			var hovered: Control = root.gui_get_hovered_control() if root.has_method("gui_get_hovered_control") else null
			return {"ok": true, "size": _vec(Vector2(root.size)), "visible_rect": _vec(root.get_visible_rect().size),
				"final_transform_scale": _vec(root.get_final_transform().get_scale()),
				"window_position": _vec(Vector2(DisplayServer.window_get_position())), "window_size": _vec(Vector2(DisplayServer.window_get_size())),
				"screen_scale": DisplayServer.screen_get_scale(), "screen_size": _vec(Vector2(DisplayServer.screen_get_size())), "window_pid": OS.get_process_id(), "mouse": _vec(root.get_mouse_position()),
				"focus": str(focus.get_path()) if focus != null else "", "hovered": str(hovered.get_path()) if hovered != null else "",
				"display": DisplayServer.get_name(), "engine": Engine.get_version_info().get("string", "")}
		"tree":
			var rows: Array = []
			var start := root.get_node_or_null(str(command.get("root", "/root"))) if str(command.get("root", "")).begins_with("/root") else root
			if start == null:
				return {"ok": false, "error": "Missing tree root"}
			_walk(start, rows, 0, int(command.get("max_depth", 20)))
			_write_output(_safe_name(str(command.get("file", "tree.json"))), rows)
			return {"ok": true, "count": rows.size()}
		"screenshot":
			await RenderingServer.frame_post_draw
			var image := root.get_texture().get_image()
			if image == null or image.is_empty():
				return {"ok": false, "error": "Viewport image unavailable"}
			var filename := _safe_name(str(command.get("file", "screen.png")))
			var error := image.save_png(output_dir.path_join(filename))
			return {"ok": error == OK, "file": filename, "width": image.get_width(), "height": image.get_height()}
		"record":
			return await _record(command)
		"record_actions":
			# Record the real viewport while a list of sub-commands runs (e.g. Alt + glide + release).
			var state := {"done": false, "result": {}}
			var recorder := func() -> void:
				state.result = await _record(command)
				state.done = true
			recorder.call()
			await create_timer(float(command.get("lead", 0.4))).timeout
			var results: Array = []
			for action: Variant in command.get("actions", []):
				if action is Dictionary and str(action.get("op", "")) not in ["record", "record_actions", "quit"]:
					if str(action.op) == "wait":
						await create_timer(clampf(float(action.get("seconds", 0.5)), 0.0, 10.0)).timeout
						results.append({"ok": true})
					else:
						results.append(await _execute(action))
			while not state.done:
				await process_frame
			return {"ok": state.result.get("ok", false), "recording": state.result, "actions": results}
		"move":
			await _move(Vector2(float(command.get("x", 0)), float(command.get("y", 0))))
			return {"ok": true, "mouse": _vec(root.get_mouse_position())}
		"glide":
			# Smooth synthetic mouse path while e.g. a key is held (QA only).
			var from := root.get_mouse_position()
			var to := Vector2(float(command.get("x", 0)), float(command.get("y", 0)))
			var steps := clampi(int(command.get("steps", 12)), 1, 120)
			for step in range(1, steps + 1):
				await _move(from.lerp(to, step / float(steps)))
			return {"ok": true, "mouse": _vec(root.get_mouse_position())}
		"click":
			var point := Vector2(float(command.get("x", 0)), float(command.get("y", 0)))
			var index := MOUSE_BUTTON_RIGHT if str(command.get("button", "left")) == "right" else MOUSE_BUTTON_LEFT
			await _move(point)
			await _button(point, true, index)
			await _button(point, false, index)
			await create_timer(0.35).timeout
			return {"ok": true, "point": _vec(point)}
		"drag":
			var start := Vector2(float(command.get("x", 0)), float(command.get("y", 0)))
			var end := Vector2(float(command.get("to_x", 0)), float(command.get("to_y", 0)))
			await _move(start)
			await _button(start, true)
			for step in range(1, 13):
				await _move(start.lerp(end, step / 12.0), MOUSE_BUTTON_MASK_LEFT)
			await _button(end, false)
			await create_timer(0.45).timeout
			return {"ok": true}
		"scroll":
			var at := Vector2(float(command.get("x", 960)), float(command.get("y", 540)))
			var down := str(command.get("dir", "down")) == "down"
			await _move(at)
			for i in clampi(int(command.get("count", 3)), 1, 30):
				var index := MOUSE_BUTTON_WHEEL_DOWN if down else MOUSE_BUTTON_WHEEL_UP
				await _button(at, true, index)
				await _button(at, false, index)
			await create_timer(0.6).timeout
			return {"ok": true}
		"key":
			var name := str(command.get("key", ""))
			if not KEYS.has(name):
				return {"ok": false, "error": "Unsupported key"}
			var action := str(command.get("action", "tap"))
			if action in ["press", "tap"]:
				_key_event(KEYS[name], true)
				await process_frame
			if action == "echo":
				_key_event(KEYS[name], true, true)
				await process_frame
			if action in ["release", "tap"]:
				_key_event(KEYS[name], false)
				await process_frame
			await process_frame
			return {"ok": true, "alt_down": Input.is_key_pressed(KEY_ALT)}
		"focus_out":
			# Godot delivers this notification when the OS window loses focus (e.g. Alt+Tab).
			var target := _overlay()
			if target == null:
				return {"ok": false, "error": "Overlay missing"}
			target.notification(Node.NOTIFICATION_APPLICATION_FOCUS_OUT)
			await process_frame
			return {"ok": true, "kind": "synthetic focus-out notification"}
		"text_focus":
			# Stand-in for a chat/search box: a focused LineEdit above everything.
			var field := root.get_node_or_null("PssQaTextField") as LineEdit
			if field == null:
				field = LineEdit.new()
				field.name = "PssQaTextField"
				field.position = Vector2(40, 40)
				field.size = Vector2(300, 40)
				root.add_child(field)
			field.grab_focus()
			await process_frame
			return {"ok": field.has_focus()}
		"text_unfocus":
			var existing := root.get_node_or_null("PssQaTextField")
			if existing != null:
				existing.queue_free()
			await process_frame
			return {"ok": true}
		"map_info":
			return _map_info()
		"lines":
			var lines := _lines()
			_write_output(_safe_name(str(command.get("file", "lines.json"))), lines)
			return {"ok": true, "players": lines.size(), "lines": lines.map(func(p): return p.lines.size())}
		"overlay":
			var overlay := _overlay()
			if overlay == null or not overlay.has_method("debug_state"):
				return {"ok": false, "error": "Pop Spire Stamps overlay not present"}
			return {"ok": true, "state": overlay.call("debug_state")}
		"probe":
			return await _probe(command)
		"input_map":
			var rows := {}
			for action in InputMap.get_actions():
				var texts: Array = []
				for event in InputMap.action_get_events(action):
					texts.append(event.as_text())
				if not texts.is_empty():
					rows[str(action)] = texts
			return {"ok": true, "actions": rows}
		"console":
			var text := str(command.get("text", ""))
			if text.get_slice(" ", 0) not in ["help", "room", "fight", "act", "gold", "travel", "map", "kill", "godmode", "instant"]:
				return {"ok": false, "error": "Command is outside the isolated map QA recipe"}
			var console := main_game.get_node_or_null("CanvasLayer/ConsoleScreen")
			var field := main_game.get_node_or_null("CanvasLayer/ConsoleScreen/InputContainer/InputBufferContainer/InputBuffer") as LineEdit
			var buffer := main_game.get_node_or_null("CanvasLayer/ConsoleScreen/OutputContainer/OutputBuffer") as RichTextLabel
			if field == null or buffer == null or console == null or not console.has_method("ProcessCommand") or text.length() > 200 or "\n" in text:
				return {"ok": false, "error": "Native console unavailable or invalid command"}
			field.text = text
			console.call("ProcessCommand")
			await create_timer(0.7).timeout
			return {"ok": true, "native_output": buffer.get_parsed_text().right(2500)}
		"quit":
			call_deferred("quit", 0)
			return {"ok": true, "quit_requested": true}
		_:
			return {"ok": false, "error": "Unsupported command"}

func _map_info() -> Dictionary:
	var screen := _map_screen()
	if screen == null:
		return {"ok": false, "error": "NMapScreen not found"}
	var drawings: Control = screen.get("Drawings")
	var info := {"ok": true, "path": str(screen.get_path()), "is_open": screen.get("IsOpen"), "visible": screen.is_visible_in_tree(),
		"input_disabled": screen.get("_isInputDisabled"), "drawing_input": str(screen.get("_drawingInput"))}
	var container: Control = screen.get("_mapContainer")
	if container != null:
		info["map_container_position"] = _vec(container.position)
	if drawings != null:
		info["drawings"] = {"path": str(drawings.get_path()), "size": _vec(drawings.size), "global_origin": _vec(drawings.get_global_transform().origin),
			"global_scale": _vec(drawings.get_global_transform().get_scale()), "initialized": drawings.get("_initialized"),
			"local_mode": drawings.call("GetLocalDrawingMode", false), "local_drawing": drawings.call("IsLocalDrawing"),
			"last_message_msec": drawings.get("_lastMessageMsec"), "children": drawings.get_child_count()}
	var points: Array = []
	var holder: Node = screen.get_node_or_null("TheMap/Points")
	if holder != null:
		for point in holder.get_children():
			if point is Control:
				points.append({"name": str(point.name), "center": _vec((point as Control).get_global_rect().get_center()), "size": _vec((point as Control).size)})
	info["points"] = points.slice(0, 60)
	return info

func _lines() -> Array:
	var screen := _map_screen()
	var out: Array = []
	if screen == null:
		return out
	var drawings: Control = screen.get("Drawings")
	if drawings == null:
		return out
	for state in drawings.get_children():
		var viewport := state.get_node_or_null("DrawViewport")
		if viewport == null:
			continue
		var player := {"node": str(state.name), "lines": []}
		for line in viewport.get_children():
			if line is Line2D:
				var pts: Array = []
				for p in (line as Line2D).points:
					pts.append(_vec(p * 2.0))  # stored at half resolution; report drawing-local
				player.lines.append({"color": (line as Line2D).default_color.to_html(), "width": (line as Line2D).width, "points": pts})
		out.append(player)
	return out

## Feasibility probe: drive the native drawing API without any mod (no gameplay change).
func _probe(command: Dictionary) -> Dictionary:
	var report := {"ok": false}
	var screen := _map_screen()
	if screen == null:
		report.error = "NMapScreen not found"
		return report
	var drawings: Control = screen.get("Drawings")
	report.drawings_found = drawings != null
	if drawings == null:
		return report
	for method in ["UpdateCurrentLinePositionLocal", "StopLineLocal", "SetDrawingModeLocal", "GetLocalDrawingMode", "IsLocalDrawing", "BeginLineLocal", "ClearDrawnLinesLocal"]:
		report["has_" + method] = drawings.has_method(method)
	var script: Variant = load("res://src/Core/Nodes/Screens/Map/NMouseModeMapDrawingInput.cs")
	report.script_loaded = script != null
	report.script_class = str(script.get_class()) if script != null else ""
	if script == null or str(command.get("mode", "")) == "dry":
		report.ok = script != null
		return report
	var beginner: Object = script.new()
	report.instance_class = beginner.get_class() if beginner != null else ""
	report.has_process = beginner != null and beginner.has_method("ProcessMouseDrawingEvent")
	if not report.has_process:
		return report
	beginner.set("_drawings", drawings)
	beginner.set("DrawingMode", 1)
	report.readback_drawings = beginner.get("_drawings") == drawings
	var previous: int = drawings.call("GetLocalDrawingMode", false)
	report.previous_mode = previous
	var before_msec: Variant = drawings.get("_lastMessageMsec")
	report.last_message_before = before_msec
	if previous != 1:
		drawings.call("SetDrawingModeLocal", 1)
	var center := Vector2(float(command.get("x", 960)), float(command.get("y", 540)))
	var local_center := drawings.get_global_transform().affine_inverse() * center
	var strokes := [[Vector2(-40, -40), Vector2(0, 0), Vector2(40, 40)], [Vector2(40, -40), Vector2(0, 0), Vector2(-40, 40)]]
	var begun := []
	for stroke in strokes:
		var first: Vector2 = local_center + stroke[0]
		var event := InputEventMouseButton.new()
		event.button_index = MOUSE_BUTTON_LEFT
		event.pressed = true
		event.global_position = drawings.get_global_transform() * first
		event.position = event.global_position
		beginner.call("ProcessMouseDrawingEvent", event)
		begun.append(drawings.call("IsLocalDrawing"))
		for i in range(1, stroke.size()):
			drawings.call("UpdateCurrentLinePositionLocal", local_center + stroke[i])
		drawings.call("StopLineLocal")
	report.begun = begun
	var start := Time.get_ticks_msec()
	while Time.get_ticks_msec() - start < 400:
		await process_frame
		if drawings.get("_lastMessageMsec") != before_msec:
			break
	report.last_message_after = drawings.get("_lastMessageMsec")
	report.flush_wait_ms = Time.get_ticks_msec() - start
	if previous != 1:
		drawings.call("SetDrawingModeLocal", previous)
	report.mode_after = drawings.call("GetLocalDrawingMode", false)
	beginner.free()
	report.lines = _lines().map(func(p): return p.lines.size())
	report.ok = begun.all(func(b): return b)
	return report

func _record(command: Dictionary) -> Dictionary:
	var name := _safe_name(str(command.get("file", "capture")))
	if name == "invalid-output-name.json": return {"ok": false, "error": "Invalid recording name"}
	var folder := output_dir.path_join(name)
	if DirAccess.dir_exists_absolute(folder): return {"ok": false, "error": "Recording already exists"}
	DirAccess.make_dir_recursive_absolute(folder)
	var seconds := clampf(float(command.get("seconds", 6)), 1, 20)
	var fps := clampf(float(command.get("fps", 15)), 4, 30)
	var width := clampi(int(command.get("width", 1280)), 640, 1920)
	var start := Time.get_ticks_msec()
	var frames: Array = []
	while Time.get_ticks_msec() - start < seconds * 1000:
		await RenderingServer.frame_post_draw
		var stamp := Time.get_ticks_msec() - start
		var frame := root.get_texture().get_image()
		var height := int(round(frame.get_height() * width / float(frame.get_width())))
		frame.resize(width, height, Image.INTERPOLATE_LANCZOS)
		var filename := "%05d.jpg" % frames.size()
		if frame.save_jpg(folder.path_join(filename), 0.92) != OK:
			return {"ok": false, "error": "Frame write failed"}
		frames.append({"file": filename, "actualtime_ms": stamp})
		var wait := maxf(0.001, (frames.size() * 1000.0 / fps - (Time.get_ticks_msec() - start)) / 1000.0)
		await create_timer(wait).timeout
	var meta := {"kind": "actual game viewport recording (isolated QA copy)", "frames": frames, "elapsed_ms": Time.get_ticks_msec() - start, "requested_fps": fps}
	var file := FileAccess.open(folder.path_join("capture.pending"), FileAccess.WRITE)
	if file == null: return {"ok": false, "error": "Capture metadata unavailable"}
	file.store_string(JSON.stringify(meta, "  "))
	file.close()
	DirAccess.rename_absolute(folder.path_join("capture.pending"), folder.path_join("capture.json"))
	return {"ok": true, "folder": name, "frames": frames.size(), "elapsed_ms": meta.elapsed_ms}

func _walk(node: Node, rows: Array, depth: int, max_depth: int) -> void:
	if depth > max_depth or rows.size() >= 12000:
		return
	var row := {"path": str(node.get_path()), "class": node.get_class()}
	var script: Script = node.get_script() as Script
	if script != null:
		row["script"] = script.resource_path
	if node is CanvasItem:
		row["visible"] = (node as CanvasItem).is_visible_in_tree()
	if node is Control:
		var rect := (node as Control).get_global_rect()
		row["rect"] = [rect.position.x, rect.position.y, rect.size.x, rect.size.y]
	if node is Label and (node as Label).is_visible_in_tree():
		row["text"] = (node as Label).text.left(120)
	rows.append(row)
	for child in node.get_children():
		_walk(child, rows, depth + 1, max_depth)

func _safe_name(value: String) -> String:
	var cleaned := value.get_file()
	if cleaned.is_empty() or cleaned != value:
		return "invalid-output-name.json"
	return cleaned

func _write_output(filename: String, data: Variant) -> void:
	var destination := output_dir.path_join(_safe_name(filename))
	var file := FileAccess.open(destination + ".pending", FileAccess.WRITE)
	if file != null:
		file.store_string(JSON.stringify(data, "  "))
		file.close()
		DirAccess.rename_absolute(destination + ".pending", destination)

func _write_result(id: String, data: Dictionary) -> void:
	data["id"] = id
	var destination := control_dir.path_join("results").path_join(_safe_name(id + ".json"))
	var file := FileAccess.open(destination + ".pending", FileAccess.WRITE)
	if file != null:
		file.store_string(JSON.stringify(data, "  "))
		file.close()
		DirAccess.rename_absolute(destination + ".pending", destination)
