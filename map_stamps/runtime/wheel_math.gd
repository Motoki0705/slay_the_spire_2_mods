extends RefCounted
## Pure geometry for the stamp wheel and stamp placement. No scene access, so the
## headless tests can exercise every rule without the game.
##
## Screen convention: y grows downwards. Slot 0 is straight up and slots advance
## clockwise in 60 degree steps: 0 up, 1 upper-right, 2 lower-right, 3 down,
## 4 lower-left, 5 upper-left.

const SLOT_COUNT := 6

## Slot whose 60 degree sector contains `offset`, or -1 inside the dead zone.
static func slot_for_offset(offset: Vector2, dead_zone: float, count := SLOT_COUNT) -> int:
	if count <= 0 or not offset.is_finite() or offset.length() < dead_zone:
		return -1
	var angle := atan2(offset.x, -offset.y)  # 0 = up, positive = clockwise on screen
	var span := TAU / count
	return int(floor(fposmod(angle + span * 0.5, TAU) / span)) % count

## Unit vector pointing at the middle of `slot`.
static func slot_direction(slot: int, count := SLOT_COUNT) -> Vector2:
	var angle := slot * TAU / count
	return Vector2(sin(angle), -cos(angle))

## Where the knob (the wheel's "centre of gravity") is pulled to: the cursor offset,
## kept inside the ring.
static func knob_target(cursor_offset: Vector2, limit: float) -> Vector2:
	if not cursor_offset.is_finite():
		return Vector2.ZERO
	return cursor_offset.limit_length(maxf(limit, 0.0))

## One step of an under-damped spring that pulls `position` towards `target`.
## Returns [position, velocity]. Sub-stepped and clamped so a long frame cannot explode.
static func spring_step(position: Vector2, velocity: Vector2, target: Vector2, dt: float, limit: float,
		omega := 30.0, damping := 0.62) -> Array:
	dt = clampf(dt, 0.0, 0.1)
	var steps := maxi(1, int(ceil(dt / (1.0 / 240.0))))
	var h := dt / steps
	for i in steps:
		var acceleration := (target - position) * omega * omega - velocity * (2.0 * damping * omega)
		velocity += acceleration * h
		position += velocity * h
		if position.length() > limit:
			var normal := position.normalized()
			position = normal * limit
			var outward := velocity.dot(normal)
			if outward > 0.0:
				velocity -= normal * outward
	return [position, velocity]

## Move the stamp centre so the whole [-1, 1] box (scaled by half_size) stays inside `area`
## (the native drawing surface). Returns the original centre when it already fits.
static func fit_center(center: Vector2, half_size: float, area: Rect2, margin := 6.0) -> Vector2:
	var pad := half_size + margin
	var low := area.position + Vector2(pad, pad)
	var high := area.end - Vector2(pad, pad)
	var result := center
	result.x = area.get_center().x if low.x > high.x else clampf(center.x, low.x, high.x)
	result.y = area.get_center().y if low.y > high.y else clampf(center.y, low.y, high.y)
	return result

## Scale normalised strokes (x, y in [-1, 1], y down) to drawing-local points around
## `center`. Consecutive points closer than `min_step` pixels are merged (invisible under the
## ~8 px native line, and every point costs one network event); a stroke's end point is kept.
static func place_strokes(strokes: Array, center: Vector2, half_size: float, min_step := 1.5) -> Array[PackedVector2Array]:
	var placed: Array[PackedVector2Array] = []
	for stroke: PackedVector2Array in strokes:
		var out := PackedVector2Array()
		for i in stroke.size():
			var q := center + stroke[i] * half_size
			if out.is_empty() or out[out.size() - 1].distance_to(q) >= min_step:
				out.append(q)
			elif i == stroke.size() - 1 and out.size() > 1:
				out[out.size() - 1] = q
		if not out.is_empty():
			placed.append(out)
	return placed

## Native events one stamp costs: one per point (BeginLine/ContinueLine) plus EndLine.
static func event_count(strokes: Array) -> int:
	var total := 0
	for stroke: PackedVector2Array in strokes:
		total += stroke.size() + 1
	return total
