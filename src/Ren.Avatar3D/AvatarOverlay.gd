extends Node3D

const COMMAND_PORT := 47321
const AVATAR_SCENE := preload("res://assets/RenAvatar.runtime.glb")
const WINDOW_SIZE := Vector2i(480, 640)
const IDLE_NAMES := ["Ren_Idle", "Idle", "idle"]

var avatar: Node3D
var animation_player: AnimationPlayer
var skeleton: Skeleton3D
var face_meshes: Array[MeshInstance3D] = []
var morphs := {}
var udp := PacketPeerUDP.new()
var feedback := PacketPeerUDP.new()
var speaking := false
var speech_level := 0.0
var target_speech_level := 0.0
var blink_value := 0.0
var blink_time := 0.0
var next_blink := 3.5
var look_target := Vector2.ZERO
var autonomous_look := Vector2.ZERO
var capture_requested := false
var capture_frames := 0
var current_animation := ""
var bubble_panel: PanelContainer
var bubble_label: Label
var bubble_expires_at := 0
var last_window_position := Vector2i(-99999, -99999)
var window_move_from := Vector2.ZERO
var window_move_to := Vector2.ZERO
var window_move_elapsed := 0.0
var window_move_duration := 0.0
var user_dragging := false
var parent_process_id := 0
var parent_check_elapsed := 0.0
var ponytail_bones: Array[int] = []
var ponytail_rest: Array[Quaternion] = []
var ponytail_angles: Array[Vector2] = []
var ponytail_velocity: Array[Vector2] = []
var spring_last_window_position := Vector2.ZERO
var spring_window_velocity := Vector2.ZERO


func _ready() -> void:
	RenderingServer.set_default_clear_color(Color(0, 0, 0, 0))
	get_window().transparent_bg = true
	DisplayServer.window_set_size(WINDOW_SIZE)
	DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_BORDERLESS, true)
	DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_ALWAYS_ON_TOP, true)
	DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_NO_FOCUS, true)
	if DisplayServer.has_feature(DisplayServer.FEATURE_WINDOW_TRANSPARENCY):
		DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_TRANSPARENT, true)
	# Only the character silhouette receives mouse input; the empty transparent
	# corners stay click-through to the desktop.
	DisplayServer.window_set_mouse_passthrough(PackedVector2Array([
		Vector2(142, 38), Vector2(338, 38), Vector2(388, 610), Vector2(92, 610)
	]))

	_setup_environment()
	avatar = AVATAR_SCENE.instantiate()
	avatar.name = "Ren"
	add_child(avatar)
	avatar.position = Vector3(0.0, -0.82, 0.0)
	avatar.rotation_degrees.y = 0.0
	_cache_runtime_nodes(avatar)
	_cache_spring_bones()
	_apply_runtime_palette(avatar)
	_setup_bubble()
	play_animation("Ren_Idle", 0.0)
	if animation_player != null:
		animation_player.animation_finished.connect(_on_animation_finished)

	var bind_error := udp.bind(COMMAND_PORT, "127.0.0.1")
	feedback.set_dest_address("127.0.0.1", COMMAND_PORT + 1)
	print("REN_AVATAR_UDP=", COMMAND_PORT, " bind=", bind_error)
	print("REN_AVATAR_ANIMATIONS=", _animation_names())
	print("REN_AVATAR_MORPHS=", morphs.keys())

	capture_requested = "--capture" in OS.get_cmdline_user_args()
	for argument in OS.get_cmdline_user_args():
		if argument.begins_with("--ren-parent-pid="):
			parent_process_id = int(argument.trim_prefix("--ren-parent-pid="))
	if capture_requested:
		DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_ALWAYS_ON_TOP, false)
	_emit_window_position(true)


func _setup_environment() -> void:
	var camera := Camera3D.new()
	camera.name = "RenCamera"
	camera.position = Vector3(0.0, 0.10, 3.65)
	camera.fov = 28.0
	camera.look_at_from_position(camera.position, Vector3(0.0, 0.08, 0.0), Vector3.UP)
	add_child(camera)

	var key := DirectionalLight3D.new()
	key.name = "RenKeyLight"
	key.light_color = Color(0.72, 0.82, 1.0)
	key.light_energy = 1.55
	key.rotation_degrees = Vector3(-28, -24, 0)
	add_child(key)

	var fill := OmniLight3D.new()
	fill.name = "RenFillLight"
	fill.light_color = Color(0.20, 0.38, 1.0)
	fill.light_energy = 2.1
	fill.omni_range = 5.0
	fill.position = Vector3(1.8, 1.2, 2.0)
	add_child(fill)

	var environment := Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = Color(0, 0, 0, 0)
	environment.background_energy_multiplier = 0.0
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color(0.18, 0.24, 0.48)
	environment.ambient_light_energy = 0.72
	environment.tonemap_mode = Environment.TONE_MAPPER_FILMIC
	var world := WorldEnvironment.new()
	world.environment = environment
	add_child(world)


func _cache_runtime_nodes(root: Node) -> void:
	for child in root.find_children("*", "AnimationPlayer", true, false):
		if animation_player == null:
			animation_player = child as AnimationPlayer
	for child in root.find_children("*", "Skeleton3D", true, false):
		if skeleton == null:
			skeleton = child as Skeleton3D
	for child in root.find_children("*", "MeshInstance3D", true, false):
		var mesh_instance := child as MeshInstance3D
		if mesh_instance.mesh == null or mesh_instance.mesh.get_blend_shape_count() == 0:
			continue
		face_meshes.append(mesh_instance)
		for index in mesh_instance.mesh.get_blend_shape_count():
			var shape_name := str(mesh_instance.mesh.get_blend_shape_name(index))
			morphs[shape_name] = {"mesh": mesh_instance, "index": index}


func _apply_runtime_palette(root: Node) -> void:
	# Blender's VRM MToon preview and plain glTF runtimes interpret the source
	# material graph differently. Runtime overrides keep Ren's approved palette
	# identical in the lightweight desktop renderer without changing her VRM.
	for child in root.find_children("*", "MeshInstance3D", true, false):
		var mesh_instance := child as MeshInstance3D
		if mesh_instance.mesh == null:
			continue
		for surface_index in mesh_instance.mesh.get_surface_count():
			var source := mesh_instance.mesh.surface_get_material(surface_index)
			if source == null:
				continue
			var material := source.duplicate() as Material
			if material == null:
				continue
			var material_name := source.resource_name
			if material is StandardMaterial3D:
				var standard := material as StandardMaterial3D
				standard.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
				if "_SKIN" in material_name:
					standard.albedo_color = Color(0.58, 0.31, 0.19, 1.0)
				elif "_HAIR" in material_name or "PonytailBlack" in material_name:
					standard.albedo_color = Color(0.015, 0.020, 0.055, 1.0)
				elif "HairBlueHighlight" in material_name:
					standard.albedo_color = Color(0.025, 0.10, 0.38, 1.0)
				elif "EyeIris" in material_name:
					var iris_shader := Shader.new()
					iris_shader.code = """
shader_type spatial;
render_mode unshaded, cull_disabled;
uniform sampler2D iris_texture : source_color;
void fragment() {
	vec4 source = texture(iris_texture, UV);
	float value = dot(source.rgb, vec3(0.299, 0.587, 0.114));
	ALBEDO = mix(vec3(0.025, 0.012, 0.09), vec3(0.50, 0.32, 1.0), smoothstep(0.04, 0.82, value));
	ALPHA = source.a;
}
"""
					var iris_material := ShaderMaterial.new()
					iris_material.shader = iris_shader
					iris_material.set_shader_parameter("iris_texture", standard.albedo_texture)
					mesh_instance.set_surface_override_material(surface_index, iris_material)
					continue
				elif "Tops" in material_name or "IndigoWrap" in material_name:
					standard.albedo_color = Color(0.035, 0.055, 0.28, 1.0)
				elif "Undersuit" in material_name:
					standard.albedo_color = Color(0.008, 0.012, 0.038, 1.0)
				elif "CopperTrim" in material_name:
					standard.albedo_color = Color(0.78, 0.32, 0.10, 1.0)
				elif "CyanCrystal" in material_name:
					standard.albedo_color = Color(0.0, 0.65, 1.0, 1.0)
				elif "VioletCrystal" in material_name:
					standard.albedo_color = Color(0.42, 0.10, 1.0, 1.0)
			mesh_instance.set_surface_override_material(surface_index, material)


func _setup_bubble() -> void:
	var layer := CanvasLayer.new()
	layer.name = "RenBubbleLayer"
	add_child(layer)
	bubble_panel = PanelContainer.new()
	bubble_panel.name = "RenBubble"
	bubble_panel.position = Vector2(48, 12)
	bubble_panel.size = Vector2(384, 72)
	bubble_panel.visible = false
	bubble_panel.mouse_filter = Control.MOUSE_FILTER_IGNORE
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.035, 0.075, 0.12, 0.94)
	style.border_color = Color(0.35, 0.85, 1.0, 0.78)
	style.set_border_width_all(1)
	style.set_corner_radius_all(16)
	style.content_margin_left = 14
	style.content_margin_right = 14
	style.content_margin_top = 9
	style.content_margin_bottom = 9
	bubble_panel.add_theme_stylebox_override("panel", style)
	bubble_label = Label.new()
	bubble_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	bubble_label.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	bubble_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	bubble_label.add_theme_color_override("font_color", Color(0.94, 0.99, 1.0))
	bubble_label.add_theme_font_size_override("font_size", 14)
	bubble_panel.add_child(bubble_label)
	layer.add_child(bubble_panel)


func _cache_spring_bones() -> void:
	if skeleton == null:
		return
	for index in range(1, 7):
		var bone_index := skeleton.find_bone("Ren_Ponytail_%02d" % index)
		if bone_index < 0:
			continue
		ponytail_bones.append(bone_index)
		ponytail_rest.append(skeleton.get_bone_pose_rotation(bone_index))
		ponytail_angles.append(Vector2.ZERO)
		ponytail_velocity.append(Vector2.ZERO)
	spring_last_window_position = Vector2(DisplayServer.window_get_position())


func _show_bubble(text: String, ttl_seconds: float) -> void:
	bubble_label.text = text.left(220)
	bubble_panel.visible = not text.is_empty()
	bubble_expires_at = Time.get_ticks_msec() + int(clamp(ttl_seconds, 1.0, 30.0) * 1000.0)


func _animation_names() -> Array[String]:
	var names: Array[String] = []
	if animation_player == null:
		return names
	for library_name in animation_player.get_animation_library_list():
		var library := animation_player.get_animation_library(library_name)
		for animation_name in library.get_animation_list():
			names.append(str(animation_name))
	return names


func _resolve_animation(requested: String) -> String:
	if animation_player == null:
		return ""
	var requested_lower := requested.to_lower()
	for available in _animation_names():
		if available.to_lower() == requested_lower or available.to_lower().ends_with("/" + requested_lower):
			return available
	for available in _animation_names():
		if requested_lower in available.to_lower():
			return available
	return ""


func play_animation(requested: String, blend := 0.18) -> void:
	var resolved := _resolve_animation(requested)
	if resolved.is_empty():
		for fallback in IDLE_NAMES:
			resolved = _resolve_animation(fallback)
			if not resolved.is_empty():
				break
	if resolved.is_empty() or resolved == current_animation:
		return
	animation_player.play(resolved, blend)
	current_animation = resolved


func _process(delta: float) -> void:
	if parent_process_id > 0:
		parent_check_elapsed += delta
		if parent_check_elapsed >= 2.0:
			parent_check_elapsed = 0.0
			if not OS.is_process_running(parent_process_id):
				get_tree().quit(0)
				return
	_poll_commands()
	_update_window_motion(delta)
	_update_cursor_gaze(delta)
	_update_hair_springs(delta)
	_update_face(delta)
	if bubble_panel.visible and bubble_expires_at > 0 and Time.get_ticks_msec() >= bubble_expires_at:
		bubble_panel.visible = false
	_emit_window_position(false)
	if capture_requested:
		capture_frames += 1
		if capture_frames == 24:
			var output := ProjectSettings.globalize_path("res://../../artifacts/3d/ren-avatar-godot-preview.png")
			var texture := get_viewport().get_texture()
			if texture == null:
				print("REN_AVATAR_CAPTURE_SKIPPED=no viewport texture")
			else:
				var image := texture.get_image()
				if image == null:
					print("REN_AVATAR_CAPTURE_SKIPPED=no viewport image")
				else:
					var error := image.save_png(output)
					print("REN_AVATAR_CAPTURE=", output, " error=", error)
			get_tree().quit(0)


func _poll_commands() -> void:
	while udp.get_available_packet_count() > 0:
		var packet := udp.get_packet().get_string_from_utf8()
		var command = JSON.parse_string(packet)
		if typeof(command) != TYPE_DICTIONARY:
			continue
		_handle_command(command)


func _handle_command(command: Dictionary) -> void:
	var kind := str(command.get("type", ""))
	match kind:
		"animation":
			play_animation(str(command.get("name", "Ren_Idle")), float(command.get("blend", 0.18)))
		"speaking":
			speaking = bool(command.get("value", false))
			if not speaking:
				target_speech_level = 0.0
		"speech_level":
			target_speech_level = clamp(float(command.get("value", 0.0)), 0.0, 1.0)
		"look":
			look_target = Vector2(clamp(float(command.get("x", 0.0)), -1.0, 1.0), clamp(float(command.get("y", 0.0)), -1.0, 1.0))
		"move":
			_start_window_move(
				Vector2i(int(command.get("x", 0)), int(command.get("y", 0))),
				float(command.get("duration", 0.0)))
		"bubble":
			_show_bubble(str(command.get("text", "")), float(command.get("ttl", 4.0)))
		"hide_bubble":
			bubble_panel.visible = false
		"visible":
			DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_WINDOWED if bool(command.get("value", true)) else DisplayServer.WINDOW_MODE_MINIMIZED)
		"quit":
			get_tree().quit(0)


func _start_window_move(target: Vector2i, duration: float) -> void:
	window_move_from = Vector2(DisplayServer.window_get_position())
	window_move_to = Vector2(target)
	window_move_elapsed = 0.0
	window_move_duration = max(0.0, duration)
	if window_move_duration <= 0.001:
		DisplayServer.window_set_position(target)


func _update_window_motion(delta: float) -> void:
	if window_move_duration <= 0.001:
		return
	window_move_elapsed += delta
	var progress: float = clampf(window_move_elapsed / window_move_duration, 0.0, 1.0)
	var eased: float = progress * progress * (3.0 - 2.0 * progress)
	DisplayServer.window_set_position(Vector2i(window_move_from.lerp(window_move_to, eased)))
	if progress >= 1.0:
		window_move_duration = 0.0


func _emit_window_position(force: bool) -> void:
	var position := DisplayServer.window_get_position()
	if not force and position == last_window_position:
		return
	last_window_position = position
	var message := {"type": "position", "x": position.x, "y": position.y, "user_drag": user_dragging}
	feedback.put_packet(JSON.stringify(message).to_utf8_buffer())


func _on_animation_finished(_animation_name: StringName) -> void:
	current_animation = ""
	play_animation("Ren_Idle", 0.18)


func _update_cursor_gaze(delta: float) -> void:
	var window_position := DisplayServer.window_get_position()
	var cursor := DisplayServer.mouse_get_position()
	var center := Vector2(window_position) + Vector2(WINDOW_SIZE) * 0.5
	var cursor_look := Vector2(
		clamp((cursor.x - center.x) / 560.0, -1.0, 1.0),
		clamp((cursor.y - center.y) / 460.0, -1.0, 1.0)
	)
	autonomous_look = autonomous_look.lerp(cursor_look, 1.0 - exp(-delta * 4.0))
	look_target = look_target.lerp(autonomous_look, 1.0 - exp(-delta * 2.0))
	if skeleton == null:
		return
	var head_index := skeleton.find_bone("J_Bip_C_Head")
	if head_index >= 0:
		var yaw := -look_target.x * 0.16
		var pitch := -look_target.y * 0.09
		skeleton.set_bone_pose_rotation(head_index, Quaternion(Vector3.UP, yaw) * Quaternion(Vector3.RIGHT, pitch))


func _update_hair_springs(delta: float) -> void:
	if skeleton == null or ponytail_bones.is_empty():
		return
	var window_position := Vector2(DisplayServer.window_get_position())
	var frame_motion := (window_position - spring_last_window_position) / maxf(delta, 0.001)
	spring_last_window_position = window_position
	spring_window_velocity = spring_window_velocity.lerp(frame_motion, 1.0 - exp(-delta * 9.0))
	var idle_sway := sin(Time.get_ticks_msec() * 0.0014) * 0.018
	for index in ponytail_bones.size():
		var response := 0.55 + float(index) * 0.16
		var target := Vector2(
			clamp(-spring_window_velocity.x * 0.000075 * response, -0.20, 0.20) + idle_sway * response,
			clamp(spring_window_velocity.y * 0.000045 * response, -0.11, 0.11))
		var stiffness := 18.0 - float(index) * 1.2
		var damping := 7.0 - float(index) * 0.35
		var acceleration := (target - ponytail_angles[index]) * stiffness - ponytail_velocity[index] * damping
		ponytail_velocity[index] += acceleration * delta
		ponytail_angles[index] += ponytail_velocity[index] * delta
		ponytail_angles[index].x = clamp(ponytail_angles[index].x, -0.24, 0.24)
		ponytail_angles[index].y = clamp(ponytail_angles[index].y, -0.14, 0.14)
		var spring_rotation := Quaternion(Vector3.UP, ponytail_angles[index].x) * Quaternion(Vector3.RIGHT, ponytail_angles[index].y)
		skeleton.set_bone_pose_rotation(ponytail_bones[index], ponytail_rest[index] * spring_rotation)


func _update_face(delta: float) -> void:
	speech_level = lerp(speech_level, target_speech_level if speaking else 0.0, 1.0 - exp(-delta * 16.0))
	blink_time += delta
	if blink_time >= next_blink and blink_value <= 0.001:
		blink_value = 1.0
		blink_time = 0.0
		next_blink = randf_range(3.2, 6.0)
	elif blink_value > 0.001:
		blink_value = max(0.0, blink_value - delta * 8.5)

	_set_morph_by_token("Fcl_EYE_Close", blink_value)
	var phase := Time.get_ticks_msec() * 0.018
	var openness := speech_level
	_set_morph_by_token("Fcl_MTH_A", openness * (0.60 + 0.35 * sin(phase)))
	_set_morph_by_token("Fcl_MTH_O", openness * (0.28 + 0.22 * sin(phase + 1.8)))
	_set_morph_by_token("Fcl_MTH_I", openness * (0.14 + 0.10 * sin(phase + 3.1)))


func _set_morph_by_token(token: String, value: float) -> void:
	for shape_name in morphs:
		if token in str(shape_name) and not shape_name.ends_with("_L") and not shape_name.ends_with("_R"):
			var target: Dictionary = morphs[shape_name]
			var mesh := target["mesh"] as MeshInstance3D
			mesh.set_blend_shape_value(int(target["index"]), clamp(value, 0.0, 1.0))


func _input(event: InputEvent) -> void:
	if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT and event.pressed:
		user_dragging = true
		DisplayServer.window_start_drag()
	if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT and not event.pressed:
		user_dragging = false
		_emit_window_position(true)
	if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT and event.double_click:
		var message := {"type": "open_control_panel"}
		feedback.put_packet(JSON.stringify(message).to_utf8_buffer())
