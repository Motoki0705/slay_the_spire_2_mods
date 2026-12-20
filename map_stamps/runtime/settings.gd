extends RefCounted
## Build-time preferences embedded in the PCK (res://PopSpireStamps/config/settings.json).
## The build validates the same rules; an invalid file at runtime disables the MOD (fail closed).

const PATH := "res://PopSpireStamps/config/settings.json"
## Keys the game does not bind on the map (react_wheel=V, view_map=M, view_deck=D, I, P, ] are taken).
const TRIGGER_KEYS := ["Alt", "LeftAlt", "RightAlt", "Q", "E", "R", "T", "F", "G", "Z", "X", "C", "B"]
const DEFAULTS := {
	"SchemaVersion": 1,
	"Enabled": true,
	"TriggerKey": "Alt",
	"StampSize": 140.0,
	"WheelRadius": 132.0,
	"DeadZone": 26.0,
	"StrokesPerFrame": 3,
	"MaxQueuedStamps": 4,
	"MinPointStep": 1.5,
}
const RANGES := {
	"StampSize": [60.0, 400.0],
	"WheelRadius": [80.0, 260.0],
	"DeadZone": [8.0, 80.0],
	"StrokesPerFrame": [1, 24],
	"MaxQueuedStamps": [1, 8],
	"MinPointStep": [0.5, 4.0],
}

static func read(path := PATH) -> Dictionary:
	if not FileAccess.file_exists(path):
		return DEFAULTS.duplicate()
	var checked := validate(JSON.parse_string(FileAccess.get_file_as_string(path)))
	if checked.ok:
		return checked.values
	push_warning("[PopSpireStamps] Invalid PCK settings (%s); stamps disabled" % checked.error)
	var off := DEFAULTS.duplicate()
	off.Enabled = false
	return off

## {"ok": bool, "values": Dictionary, "error": String}. Missing keys take defaults; unknown keys,
## wrong types and out-of-range values are rejected.
static func validate(data: Variant) -> Dictionary:
	if not data is Dictionary:
		return {"ok": false, "values": {}, "error": "not an object"}
	var values := DEFAULTS.duplicate()
	for key: Variant in data:
		if not DEFAULTS.has(key):
			return {"ok": false, "values": {}, "error": "unknown key %s" % key}
		var value: Variant = data[key]
		var expected: Variant = DEFAULTS[key]
		if expected is bool:
			if not value is bool:
				return {"ok": false, "values": {}, "error": "%s must be true/false" % key}
		elif expected is String:
			if not value is String:
				return {"ok": false, "values": {}, "error": "%s must be a string" % key}
		elif value is bool or not (value is int or value is float) or not is_finite(float(value)):
			return {"ok": false, "values": {}, "error": "%s must be a number" % key}
		elif expected is int:
			if float(value) != floorf(float(value)):
				return {"ok": false, "values": {}, "error": "%s must be an integer" % key}
			value = int(value)
		else:
			value = float(value)
		if RANGES.has(key) and (value < RANGES[key][0] or value > RANGES[key][1]):
			return {"ok": false, "values": {}, "error": "%s outside %s..%s" % [key, RANGES[key][0], RANGES[key][1]]}
		values[key] = value
	if values.SchemaVersion != 1:
		return {"ok": false, "values": {}, "error": "SchemaVersion must be 1"}
	if values.TriggerKey not in TRIGGER_KEYS:
		return {"ok": false, "values": {}, "error": "TriggerKey must be one of %s" % ", ".join(TRIGGER_KEYS)}
	if values.DeadZone >= values.WheelRadius * 0.5:
		return {"ok": false, "values": {}, "error": "DeadZone must be under half the WheelRadius"}
	return {"ok": true, "values": values, "error": ""}

## Does `event` (press or release) belong to the configured trigger key?
static func is_trigger(event: InputEventKey, trigger: String) -> bool:
	var code := event.keycode if event.keycode != KEY_NONE else event.physical_keycode
	match trigger:
		"Alt":
			return code == KEY_ALT
		"LeftAlt":
			return code == KEY_ALT and event.location != KEY_LOCATION_RIGHT
		"RightAlt":
			return code == KEY_ALT and event.location == KEY_LOCATION_RIGHT
		_:
			return code == OS.find_keycode_from_string(trigger)

## Modifiers that make a trigger press something else (e.g. Ctrl+Alt is AltGr on many layouts).
static func has_foreign_modifiers(event: InputEventKey, trigger: String) -> bool:
	if event.ctrl_pressed or event.shift_pressed or event.meta_pressed:
		return true
	return not trigger.ends_with("Alt") and event.alt_pressed

static func trigger_keycode(trigger: String) -> Key:
	return KEY_ALT if trigger.ends_with("Alt") else OS.find_keycode_from_string(trigger)
