extends Control
## Pop Spire Stamps: hold the trigger key (Alt) on the map, steer the knob to one of six
## pieces, release to stamp. The stamp itself is drawn with the game's own map drawing.
##
## Added as the last child of the map screen by a locally generated map_screen.tscn.
## It never draws stamps itself: the wheel is a local, temporary UI.

const WheelMath := preload("res://PopSpireStamps/runtime/wheel_math.gd")
const Library := preload("res://PopSpireStamps/runtime/stamp_library.gd")
const Settings := preload("res://PopSpireStamps/runtime/settings.gd")
const NativeDrawing := preload("res://PopSpireStamps/runtime/native_map_drawing.gd")

enum Phase { IDLE, DRAWING, FLUSH }

const LOG := "[PopSpireStamps] "
const BUSY_TIMEOUT_MS := 1500
const KNOB_RADIUS := 13.0

var settings: Dictionary = {}
var slots: Array = []
var load_errors: Array = []

var _enabled := false
var _screen: Control
var _native: RefCounted
var _open := false
var _center_local := Vector2.ZERO
var _knob := Vector2.ZERO
var _knob_velocity := Vector2.ZERO
var _hover := -1
var _appear := 0.0
var _jobs: Array[Dictionary] = []
var _job: Dictionary = {}
var _phase := Phase.IDLE
var _wait_since := 0
var _font: Font
var _stats := {"opened": 0, "confirmed": 0, "cancelled": 0, "stamped": 0, "dropped": 0, "strokes": 0,
	"events": 0, "last_cancel": "", "last_stamp": {}}

func _ready() -> void:
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	focus_mode = Control.FOCUS_NONE
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	texture_filter = CanvasItem.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS
	z_index = 10
	settings = Settings.read()
	_screen = get_parent() as Control
	var loaded := Library.load_library()
	slots = loaded.slots
	load_errors = loaded.errors
	for message: String in load_errors:
		push_warning(LOG + message)
	_enabled = settings.Enabled and _screen != null and slots.any(func(s): return s != null)
	_font = get_theme_default_font()
	print(LOG, "ready enabled=", _enabled, " slots=", slots.map(func(s): return s.id if s != null else "-"))

func _exit_tree() -> void:
	_close()
	_abort_jobs("left tree")
	if _native != null:
		_native.dispose()
		_native = null

func _notification(what: int) -> void:
	# Alt+Tab or any focus loss: close without drawing. Godot also drops pressed keys then.
	if what == NOTIFICATION_APPLICATION_FOCUS_OUT or what == NOTIFICATION_WM_WINDOW_FOCUS_OUT:
		if _open:
			_cancel("focus lost")

# ---------------------------------------------------------------- input

func _input(event: InputEvent) -> void:
	if not _enabled:
		return
	if event is InputEventKey:
		var key := event as InputEventKey
		if Settings.is_trigger(key, settings.TriggerKey):
			if key.pressed:
				if _open:
					_accept()  # echo or the other Alt key
				elif not key.echo and not Settings.has_foreign_modifiers(key, settings.TriggerKey):
					var reason := _blocked_reason()
					if reason.is_empty():
						_open_wheel()
						_accept()
			elif _open:
				_confirm()
				_accept()
		elif _open and key.pressed:
			# Alt+F4 / Alt+Enter / Alt+Tab and friends keep their meaning; the wheel just closes.
			_cancel("other key")
		return
	if _open and (event is InputEventMouse or event is InputEventScreenTouch or event is InputEventScreenDrag):
		_accept()  # no clicks, drags, scrolls or hover changes leak to the map while the wheel is up

func _accept() -> void:
	get_viewport().set_input_as_handled()

func _drawings() -> Control:
	if _screen == null or not is_instance_valid(_screen):
		return null
	return _screen.get("Drawings") as Control

## Empty when the wheel may open; otherwise why not (for QA/diagnostics).
func _blocked_reason() -> String:
	if _screen == null or not is_instance_valid(_screen):
		return "no map screen"
	if not _screen.get("IsOpen") or not _screen.is_visible_in_tree():
		return "map closed"
	if _screen.get("_isInputDisabled"):
		return "map input disabled"
	var tween: Variant = _screen.get("_actAnimTween")
	if tween is Tween and is_instance_valid(tween) and (tween as Tween).is_running():
		return "act animation"
	var drawings := _drawings()
	if drawings == null or not drawings.get("_initialized"):
		return "drawings not ready"
	if bool(drawings.call("IsLocalDrawing")):
		return "native line in progress"
	var focus := get_viewport().gui_get_focus_owner()
	if focus is LineEdit or focus is TextEdit:
		return "text input focused"
	var hovered := get_viewport().gui_get_hovered_control()
	if hovered != null and hovered != _screen and not _screen.is_ancestor_of(hovered):
		return "pointer over another screen"
	if not get_viewport().get_visible_rect().has_point(get_viewport().get_mouse_position()):
		return "pointer outside"
	return ""

# ---------------------------------------------------------------- wheel

func _open_wheel() -> void:
	var drawings := _drawings()
	_center_local = drawings.get_local_mouse_position()
	_open = true
	_knob = Vector2.ZERO
	_knob_velocity = Vector2.ZERO
	_hover = -1
	_appear = 0.0
	_stats.opened += 1
	queue_redraw()

func _close() -> void:
	_open = false
	_hover = -1
	queue_redraw()

func _cancel(reason: String) -> void:
	_stats.cancelled += 1
	_stats.last_cancel = reason
	_close()

func _center_here() -> Vector2:
	var drawings := _drawings()
	if drawings == null:
		return Vector2.ZERO
	return get_global_transform().affine_inverse() * (drawings.get_global_transform() * _center_local)

func _confirm() -> void:
	var offset := get_local_mouse_position() - _center_here()
	var slot := WheelMath.slot_for_offset(offset, settings.DeadZone)
	if slot < 0:
		_cancel("dead zone")
		return
	if slots[slot] == null:
		_cancel("slot disabled")
		return
	_close()
	_stats.confirmed += 1
	_enqueue(slot, _center_local)

func _process(delta: float) -> void:
	if _open:
		var reason := _still_open_reason()
		if not reason.is_empty():
			_cancel(reason)
		else:
			var offset := get_local_mouse_position() - _center_here()
			var limit: float = settings.WheelRadius - KNOB_RADIUS
			var target := WheelMath.knob_target(offset, limit)
			var stepped := WheelMath.spring_step(_knob, _knob_velocity, target, delta, limit)
			_knob = stepped[0]
			_knob_velocity = stepped[1]
			_hover = WheelMath.slot_for_offset(_knob, settings.DeadZone)
			_appear = move_toward(_appear, 1.0, delta * 9.0)
			queue_redraw()
	_pump()

func _still_open_reason() -> String:
	if _screen == null or not is_instance_valid(_screen) or not _screen.get("IsOpen") or not _screen.is_visible_in_tree():
		return "map closed"
	if _screen.get("_isInputDisabled"):
		return "map input disabled"
	if _drawings() == null:
		return "drawings gone"
	# Safety net: a release lost to the OS (focus change) must not leave the wheel up.
	if not Input.is_key_pressed(Settings.trigger_keycode(settings.TriggerKey)):
		return "trigger released elsewhere"
	return ""

# ---------------------------------------------------------------- stamping

func _enqueue(slot: int, center_local: Vector2) -> void:
	if _jobs.size() >= settings.MaxQueuedStamps:
		_stats.dropped += 1
		push_warning(LOG + "stamp queue full; stamp dropped")
		return
	_jobs.append({"slot": slot, "center": center_local, "queued_msec": Time.get_ticks_msec()})

func _native_for(drawings: Control) -> RefCounted:
	if _native != null and _native.drawings != drawings:
		if _native.in_session():
			_native.end_session()
		_native.dispose()
		_native = null
	if _native == null:
		_native = NativeDrawing.new(drawings)
		if not _native.error.is_empty():
			push_error(LOG + "native drawing unavailable: " + _native.error)
	return _native

func _abort_jobs(reason: String) -> void:
	if not _jobs.is_empty() or not _job.is_empty():
		_stats.dropped += _jobs.size() + (0 if _job.is_empty() else 1)
		push_warning(LOG + "stamps dropped: " + reason)
	_jobs.clear()
	_job = {}
	if _native != null and _native.in_session():
		_native.end_session()
	_phase = Phase.IDLE

func _pump() -> void:
	match _phase:
		Phase.IDLE:
			if _jobs.is_empty():
				return
			if not _start_next():
				return
			_draw_some()
		Phase.DRAWING:
			_draw_some()
		Phase.FLUSH:
			if not _jobs.is_empty():
				if _start_next():
					_draw_some()
			elif _native == null or _native.is_flushed():
				if _native != null:
					_native.end_session()
				_phase = Phase.IDLE

func _start_next() -> bool:
	var drawings := _drawings()
	if drawings == null or not drawings.get("_initialized"):
		_abort_jobs("map drawings unavailable")
		return false
	var native := _native_for(drawings)
	if not native.is_ready():
		_abort_jobs("native drawing unavailable")
		return false
	if native.is_drawing():
		# The player is drawing a native line right now; wait for it rather than interleave.
		if _wait_since == 0:
			_wait_since = Time.get_ticks_msec()
		elif Time.get_ticks_msec() - _wait_since > BUSY_TIMEOUT_MS:
			_wait_since = 0
			_jobs.pop_front()
			_stats.dropped += 1
		return false
	_wait_since = 0
	var request: Dictionary = _jobs.pop_front()
	var stamp: Dictionary = slots[request.slot]
	var scale := drawings.get_global_transform().get_scale().x
	var half: float = settings.StampSize * 0.5 / (scale if scale > 0.01 else 1.0)
	var center := WheelMath.fit_center(request.center, half, Rect2(Vector2.ZERO, drawings.size))
	var strokes := WheelMath.place_strokes(stamp.strokes, center, half, settings.MinPointStep)
	_job = {"id": stamp.id, "slot": request.slot, "center": center, "strokes": strokes, "next": 0,
		"events": WheelMath.event_count(strokes), "started_msec": Time.get_ticks_msec(), "frames": 0}
	native.begin_session()
	_phase = Phase.DRAWING
	return true

func _draw_some() -> void:
	if _job.is_empty():
		_phase = Phase.IDLE
		return
	var drawings := _drawings()
	if drawings == null or _native == null or _native.drawings != drawings or not _native.is_ready():
		_abort_jobs("map drawings replaced")
		return
	_job.frames += 1
	var budget: int = settings.StrokesPerFrame
	var strokes: Array = _job.strokes
	while budget > 0 and _job.next < strokes.size():
		if _native.is_drawing():
			return  # a native line opened between frames; continue when it ends
		if not _native.draw_stroke(strokes[_job.next]):
			_abort_jobs("native line could not begin")
			return
		_job.next += 1
		budget -= 1
	if _job.next >= strokes.size():
		_stats.stamped += 1
		_stats.strokes += strokes.size()
		_stats.events += _job.events
		_stats.last_stamp = {"id": _job.id, "slot": _job.slot, "center": [_job.center.x, _job.center.y],
			"strokes": strokes.size(), "points": _job.events - strokes.size(), "events": _job.events,
			"frames": _job.frames, "queued_to_done_ms": Time.get_ticks_msec() - _job.started_msec}
		_job = {}
		_native.mark_flush()
		_phase = Phase.FLUSH

# ---------------------------------------------------------------- drawing the wheel

func _draw() -> void:
	if not _open:
		return
	var c := _center_here()
	var ease_in := 1.0 - pow(1.0 - _appear, 3.0)
	var radius: float = settings.WheelRadius * lerpf(0.82, 1.0, ease_in)
	var inner: float = settings.DeadZone
	var alpha := lerpf(0.0, 1.0, ease_in)
	draw_circle(c, radius + 9.0, Color(0.13, 0.09, 0.06, 0.58 * alpha))
	var span := TAU / WheelMath.SLOT_COUNT
	for slot in WheelMath.SLOT_COUNT:
		var mid := slot * span - PI * 0.5  # screen angle; slot 0 points up
		var start := mid - span * 0.5 + 0.035
		var finish := mid + span * 0.5 - 0.035
		var points := PackedVector2Array()
		for i in 13:
			var a := lerpf(start, finish, i / 12.0)
			points.append(c + Vector2(cos(a), sin(a)) * radius)
		for i in 13:
			var a := lerpf(finish, start, i / 12.0)
			points.append(c + Vector2(cos(a), sin(a)) * (inner + 6.0))
		var active := slot == _hover and slots[slot] != null
		var fill := Color(1.0, 0.78, 0.30, 0.95 * alpha) if active else Color(0.99, 0.95, 0.86, (0.58 if slots[slot] != null else 0.16) * alpha)
		draw_colored_polygon(points, fill)
		var icon_center := c + WheelMath.slot_direction(slot) * radius * 0.63
		var icon_size := radius * (0.76 if active else 0.64)
		_draw_slot_icon(slot, icon_center, icon_size, alpha, active)
	draw_arc(c, radius, 0, TAU, 72, Color(1, 0.96, 0.88, 0.75 * alpha), 2.0, true)
	draw_arc(c, inner, 0, TAU, 40, Color(1, 0.96, 0.88, 0.55 * alpha), 2.0, true)
	var knob := c + _knob
	draw_line(c, knob, Color(1, 0.96, 0.88, 0.7 * alpha), 3.0, true)
	draw_circle(knob, KNOB_RADIUS, Color(0.96, 0.45, 0.22, alpha))
	draw_arc(knob, KNOB_RADIUS, 0, TAU, 28, Color(1, 1, 1, 0.95 * alpha), 2.5, true)
	if _hover >= 0 and slots[_hover] != null and _font != null:
		var text: String = slots[_hover].label_ja
		var size := 26
		var width := _font.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, size).x
		var at := c + Vector2(-width * 0.5, radius + 44.0)
		draw_string_outline(_font, at, text, HORIZONTAL_ALIGNMENT_LEFT, -1, size, 8, Color(0.12, 0.08, 0.05, 0.9 * alpha))
		draw_string(_font, at, text, HORIZONTAL_ALIGNMENT_LEFT, -1, size, Color(1, 0.95, 0.82, alpha))

func _draw_slot_icon(slot: int, at: Vector2, size: float, alpha: float, active: bool) -> void:
	var stamp: Variant = slots[slot]
	var tint := Color(1, 1, 1, alpha if (active or _hover < 0) else 0.82 * alpha)
	if stamp == null:
		var d := size * 0.18
		draw_line(at - Vector2(d, d), at + Vector2(d, d), Color(1, 1, 1, 0.35 * alpha), 3.0, true)
		draw_line(at + Vector2(-d, d), at + Vector2(d, -d), Color(1, 1, 1, 0.35 * alpha), 3.0, true)
		return
	var icon: Texture2D = stamp.icon
	if icon != null:
		draw_texture_rect(icon, Rect2(at - Vector2(size, size) * 0.5, Vector2(size, size)), false, tint)
		return
	for stroke: PackedVector2Array in stamp.strokes:  # no icon: preview the line data
		var line := PackedVector2Array()
		for p in stroke:
			line.append(at + p * size * 0.5)
		if line.size() > 1:
			draw_polyline(line, Color(0.2, 0.12, 0.08, tint.a), 2.5, true)

# ---------------------------------------------------------------- QA

func debug_state() -> Dictionary:
	var drawings := _drawings()
	return {"enabled": _enabled, "open": _open, "hover": _hover, "knob": [_knob.x, _knob.y],
		"center_local": [_center_local.x, _center_local.y], "center_screen": [_center_here().x, _center_here().y],
		"blocked": _blocked_reason() if not _open else "", "phase": _phase, "queued": _jobs.size(),
		"slots": slots.map(func(s): return s.id if s != null else null), "load_errors": load_errors,
		"native_error": _native.error if _native != null else "", "settings": settings, "stats": _stats,
		"drawing_mode": int(drawings.call("GetLocalDrawingMode", false)) if drawings != null else -1}
