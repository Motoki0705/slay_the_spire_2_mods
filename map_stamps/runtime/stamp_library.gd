extends RefCounted
## Loads the six stamps (line data schema 1) packed under res://PopSpireStamps/stamps/.
##
## A missing or malformed manifest/stamp/icon never raises: the affected slot is disabled
## and the reason is kept for diagnostics. The same rules are mirrored by the Python build
## (map_stamps/tools/build_pck.py) so a build receipt reports the slots the game will use.

const SCHEMA := 1
const SLOT_COUNT := 6
const MAX_STROKES := 24
const MAX_POINTS := 400
const MAX_FILE_BYTES := 256 * 1024
const COORD_LIMIT := 1.000001
const ID_PATTERN := "^[a-z][a-z0-9_]{0,31}$"
const DEFAULT_BASE := "res://PopSpireStamps/stamps"

## Returns {"slots": Array (SLOT_COUNT entries, each a stamp Dictionary or null), "errors": Array[String]}.
static func load_library(base := DEFAULT_BASE) -> Dictionary:
	var slots: Array = []
	slots.resize(SLOT_COUNT)
	var errors: Array[String] = []
	var manifest_path := base.path_join("manifest.json")
	var manifest: Variant = _read_json(manifest_path)
	var checked := validate_manifest(manifest)
	errors.append_array(checked.errors)
	for entry: Dictionary in checked.entries:
		var path: String = base.path_join(entry.file)
		var stamp := validate_stamp(_read_json(path), entry)
		if not stamp.ok:
			errors.append("%s: %s" % [entry.id, stamp.error])
			continue
		var value: Dictionary = stamp.stamp
		value["icon"] = load_icon(base.path_join("icons").path_join(entry.id + ".png"))
		slots[entry.slot] = value
	return {"slots": slots, "errors": errors}

static func _read_json(path: String) -> Variant:
	if not FileAccess.file_exists(path):
		return null
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null or file.get_length() > MAX_FILE_BYTES:
		return null
	return JSON.parse_string(file.get_as_text())

static func _is_int(value: Variant) -> bool:
	if value is int:
		return true
	return value is float and is_finite(value) and value == floorf(value)

static func _is_number(value: Variant) -> bool:
	return (value is int or value is float) and is_finite(float(value))

## {"entries": [{"id", "file", "slot"}], "errors": [...]} — invalid entries are dropped,
## the first entry claiming a slot or id wins.
static func validate_manifest(data: Variant) -> Dictionary:
	var entries: Array[Dictionary] = []
	var errors: Array[String] = []
	if not data is Dictionary:
		errors.append("manifest missing or not an object")
		return {"entries": entries, "errors": errors}
	if not _is_int(data.get("schema")) or int(data.get("schema")) != SCHEMA:
		errors.append("manifest schema must be %d" % SCHEMA)
		return {"entries": entries, "errors": errors}
	var listed: Variant = data.get("stamps")
	if not listed is Array:
		errors.append("manifest stamps must be a list")
		return {"entries": entries, "errors": errors}
	var used_slots := {}
	var used_ids := {}
	var regex := RegEx.create_from_string(ID_PATTERN)
	for raw: Variant in listed:
		if not raw is Dictionary:
			errors.append("manifest entry is not an object")
			continue
		var id: Variant = raw.get("id")
		var file: Variant = raw.get("file")
		var slot: Variant = raw.get("slot")
		if not id is String or regex.search(id) == null:
			errors.append("manifest entry has an invalid id")
			continue
		if not file is String or file != id + ".json":
			errors.append("%s: file must be %s.json" % [id, id])
			continue
		if not _is_int(slot) or int(slot) < 0 or int(slot) >= SLOT_COUNT:
			errors.append("%s: slot must be an integer 0..%d" % [id, SLOT_COUNT - 1])
			continue
		if used_slots.has(int(slot)) or used_ids.has(id):
			errors.append("%s: duplicate slot or id" % id)
			continue
		used_slots[int(slot)] = true
		used_ids[id] = true
		entries.append({"id": id, "file": file, "slot": int(slot)})
	return {"entries": entries, "errors": errors}

## {"ok": bool, "stamp": Dictionary, "error": String}. Strokes become PackedVector2Array.
static func validate_stamp(data: Variant, entry: Dictionary) -> Dictionary:
	var fail := func(message: String) -> Dictionary: return {"ok": false, "stamp": {}, "error": message}
	if not data is Dictionary:
		return fail.call("stamp file missing or not an object")
	if not _is_int(data.get("schema")) or int(data.get("schema")) != SCHEMA:
		return fail.call("schema must be %d" % SCHEMA)
	if data.get("id") != entry.id:
		return fail.call("id differs from the manifest")
	if not _is_int(data.get("slot")) or int(data.get("slot")) != entry.slot:
		return fail.call("slot differs from the manifest")
	var raw_strokes: Variant = data.get("strokes")
	if not raw_strokes is Array or raw_strokes.is_empty() or raw_strokes.size() > MAX_STROKES:
		return fail.call("strokes must be a list of 1..%d strokes" % MAX_STROKES)
	var strokes: Array[PackedVector2Array] = []
	var total := 0
	for raw_stroke: Variant in raw_strokes:
		if not raw_stroke is Array or raw_stroke.is_empty():
			return fail.call("every stroke needs at least one point")
		var points := PackedVector2Array()
		for raw_point: Variant in raw_stroke:
			if not raw_point is Array or raw_point.size() != 2 or not _is_number(raw_point[0]) or not _is_number(raw_point[1]):
				return fail.call("points must be [x, y] numbers")
			var p := Vector2(float(raw_point[0]), float(raw_point[1]))
			if absf(p.x) > COORD_LIMIT or absf(p.y) > COORD_LIMIT:
				return fail.call("points must stay within [-1, 1]")
			points.append(p.clamp(Vector2(-1, -1), Vector2(1, 1)))
		total += points.size()
		if total > MAX_POINTS:
			return fail.call("more than %d points" % MAX_POINTS)
		strokes.append(points)
	var text := func(key: String, fallback: String) -> String:
		var value: Variant = data.get(key)
		return value if value is String and not value.is_empty() else fallback
	return {"ok": true, "error": "", "stamp": {"id": entry.id, "slot": entry.slot, "strokes": strokes, "points": total,
		"label_ja": text.call("label_ja", entry.id), "meaning_ja": text.call("meaning_ja", ""), "character": text.call("character", "")}}

## Wheel icon (256x256 RGBA by contract). Decoded from the packed PNG bytes, so no import
## step is needed. Returns null when absent/invalid; the wheel then previews the strokes.
static func load_icon(path: String) -> Texture2D:
	if not FileAccess.file_exists(path):
		return null
	var bytes := FileAccess.get_file_as_bytes(path)
	if bytes.is_empty() or bytes.size() > 2 * 1024 * 1024:
		return null
	var image := Image.new()
	if image.load_png_from_buffer(bytes) != OK:
		return null
	if image.get_width() != image.get_height() or image.get_width() < 32 or image.get_width() > 512:
		return null
	image.generate_mipmaps()
	return ImageTexture.create_from_image(image)
