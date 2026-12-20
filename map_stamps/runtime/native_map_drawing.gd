extends RefCounted
## Adapter to the game's own map drawing (NMapDrawings), used from GDScript only.
##
## Lines drawn here are ordinary native lines: they use the local player's map drawing colour,
## are sent to co-op partners by the game's MapDrawingMessage (partners need no MOD), are
## saved with the run and are removed by the game's own "clear drawings" action.
##
## NMapDrawings.BeginLineLocal(Vector2, DrawingMode?) is not callable from GDScript (its
## nullable parameter is not Variant compatible), so a line is begun through the game's
## mouse-mode drawing input: an off-tree NMouseModeMapDrawingInput whose exposed
## ProcessMouseDrawingEvent() turns a left press into BeginLineLocal(point, null). The rest of
## the stroke uses the exposed UpdateCurrentLinePositionLocal / StopLineLocal.

const BEGINNER_SCRIPT := "res://src/Core/Nodes/Screens/Map/NMouseModeMapDrawingInput.cs"
const MODE_NONE := 0
const MODE_DRAWING := 1
const REQUIRED := ["UpdateCurrentLinePositionLocal", "StopLineLocal", "SetDrawingModeLocal",
	"GetLocalDrawingMode", "IsLocalDrawing"]
## Queued events are sent by the game within ~50 ms; wait for that before restoring the mode,
## because partners apply a queued line only while they still see us in Drawing mode.
const FLUSH_TIMEOUT_MS := 300

var drawings: Control
var error := ""
var _beginner: Object
var _restore_mode := -1
var _session := false
var _flush_mark: Variant = null
var _flush_start := 0

func _init(target: Control) -> void:
	drawings = target
	if not is_instance_valid(target):
		error = "map drawings node missing"
		return
	for method: String in REQUIRED:
		if not target.has_method(method):
			error = "NMapDrawings.%s unavailable" % method
			return
	var script: Script = load(BEGINNER_SCRIPT) as Script
	if script == null or not script.can_instantiate():
		error = "native drawing input script unavailable"
		return
	_beginner = script.new()
	if _beginner == null or not _beginner.has_method("ProcessMouseDrawingEvent"):
		error = "native drawing input lacks ProcessMouseDrawingEvent"
		dispose()
		return
	_beginner.set("_drawings", target)
	_beginner.set("DrawingMode", MODE_DRAWING)
	if _beginner.get("_drawings") != target:
		error = "native drawing input rejected the drawings node"
		dispose()

func is_ready() -> bool:
	return error.is_empty() and is_instance_valid(drawings) and is_instance_valid(_beginner)

func is_drawing() -> bool:
	return is_instance_valid(drawings) and bool(drawings.call("IsLocalDrawing"))

func in_session() -> bool:
	return _session

## Switch to Drawing mode (sent to partners immediately) and remember what to restore.
func begin_session() -> void:
	if _session:
		return
	_restore_mode = int(drawings.call("GetLocalDrawingMode", false))
	if _restore_mode != MODE_DRAWING:
		drawings.call("SetDrawingModeLocal", MODE_DRAWING)
	_session = true

## Draw one complete stroke synchronously (no input event can interleave). Points are in
## drawings-local coordinates. Returns false if a line was already open or could not begin.
func draw_stroke(points: PackedVector2Array) -> bool:
	if not _session or points.is_empty() or is_drawing():
		return false
	var press := InputEventMouseButton.new()
	press.button_index = MOUSE_BUTTON_LEFT
	press.button_mask = MOUSE_BUTTON_MASK_LEFT
	press.pressed = true
	var start := drawings.get_global_transform() * points[0]
	press.position = start
	press.global_position = start
	_beginner.call("ProcessMouseDrawingEvent", press)
	if not is_drawing():
		return false
	for i in range(1, points.size()):
		drawings.call("UpdateCurrentLinePositionLocal", points[i])
	drawings.call("StopLineLocal")
	return true

func mark_flush() -> void:
	_flush_mark = drawings.get("_lastMessageMsec") if is_instance_valid(drawings) else null
	_flush_start = Time.get_ticks_msec()

func is_flushed() -> bool:
	if not is_instance_valid(drawings):
		return true
	return drawings.get("_lastMessageMsec") != _flush_mark or Time.get_ticks_msec() - _flush_start >= FLUSH_TIMEOUT_MS

## Restore the mode captured by begin_session, unless something else changed it meanwhile.
func end_session() -> void:
	if not _session:
		return
	_session = false
	if not is_instance_valid(drawings):
		return
	if is_drawing():
		drawings.call("StopLineLocal")
	var now := int(drawings.call("GetLocalDrawingMode", false))
	if _restore_mode >= 0 and _restore_mode != MODE_DRAWING and now == MODE_DRAWING:
		drawings.call("SetDrawingModeLocal", _restore_mode)

func dispose() -> void:
	if is_instance_valid(_beginner):
		_beginner.free()
	_beginner = null
