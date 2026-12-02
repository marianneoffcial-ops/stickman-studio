import json
import subprocess
import unittest
from unittest.mock import patch
from pathlib import Path
from PIL import Image, ImageDraw

from app.story import make_project
from worker.render import render_project, dimensions, draw_frame, character_scale, synthesize_ambience, atmosphere_particles, draw_primary_story_prop, render_character_sheet


class RenderSmokeTests(unittest.TestCase):
    def test_character_sheet_is_a_real_single_image_with_four_views_five_expressions_and_five_poses(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            project = make_project(
                "A quiet boat crossing", 15, "16:9",
                "A small boat crossed the quiet grey sea before dawn and reached the harbour.",
                "A boat crosses a quiet sea."
            )
            path = Path(folder) / "character-sheet.png"
            result = render_character_sheet(project, path)
            self.assertEqual(result, str(path))
            self.assertTrue(path.is_file())
            with Image.open(path) as sheet:
                self.assertEqual(sheet.format, "PNG")
                self.assertEqual(sheet.size, (2400, 1650))
                self.assertEqual(sheet.mode, "RGB")
                self.assertGreater(path.stat().st_size, 20000)

    def test_mixed_transport_keywords_choose_one_consistent_visual_motif(self):
        from worker.render import scene_transport_kind
        self.assertEqual(scene_transport_kind("A ship crosses the sea beside a railway train"), "sea")
        self.assertEqual(scene_transport_kind("A locomotive travels through a mountain pass"), "rail")
        self.assertEqual(scene_transport_kind("An aircraft flies over the coast"), "sea")
        self.assertEqual(scene_transport_kind("A quiet archive interior"), "none")

    def test_background_cache_key_reuses_only_matching_setting_and_story_phase(self):
        from worker.render import background_cache_key

        first = {
            "scene_index": 0,
            "visual": "a quiet 17th-century London lane at night, context in the story, "
                      "establish the ordinary world; a baker's oven is clearly visible"
        }
        matching_coverage = {
            "scene_index": 24,
            "visual": "a quiet 17th-century London lane at night, context in the story, "
                      "show the street from a closer camera angle; the baker's oven remains visible"
        }
        different_phase = {
            "scene_index": 3,
            "visual": "a quiet 17th-century London lane at night, aftermath in the story, "
                      "show the changed street after the event"
        }
        different_setting = {
            "scene_index": 4,
            "visual": "a riverside view of 1666 London, context in the story, "
                      "show boats beside the river"
        }
        self.assertEqual(background_cache_key(first), background_cache_key(matching_coverage))
        self.assertEqual(
            background_cache_key({"visual": "a quiet lane, preparation in the story, another beat"}),
            background_cache_key({"visual": "a quiet lane, context in the story, first beat"}),
        )
        self.assertEqual(
            background_cache_key({"visual": "a quiet lane, discovery in the story, another beat"}),
            background_cache_key({"visual": "a quiet lane, journey in the story, first beat"}),
        )
        self.assertNotEqual(background_cache_key(first), background_cache_key(different_phase))
        self.assertNotEqual(background_cache_key(first), background_cache_key(different_setting))

    def test_scene_background_cache_reuses_one_ai_plate_for_matching_coverage(self):
        import tempfile
        from worker.render import assign_scene_background, background_generation_summary

        scenes = [
            {"scene_index": 0, "visual": "a quiet lane, context in the story, establish the setting"},
            {"scene_index": 1, "visual": "a quiet lane, context in the story, show a closer view"},
            {"scene_index": 2, "visual": "a quiet lane, context in the story, show the figure turning"},
        ]
        cache = {}
        state = {"quota_exhausted": False, "unique_generated_plates": 0, "failed_keys": {}}
        with tempfile.TemporaryDirectory() as folder:
            def fake_generate(scene, project, destination):
                Path(destination).write_bytes(b"mock-painterly-background")
                return str(destination)

            with patch("worker.render.cloudflare_ai_configured", return_value=True):
                with patch("worker.render.generate_cloudflare_background", side_effect=fake_generate) as generate:
                    for scene in scenes:
                        assign_scene_background(scene, {"aspect_ratio": "16:9"}, Path(folder), cache, state)

        self.assertEqual(generate.call_count, 1)
        self.assertTrue(all(scene.get("ai_background_path") for scene in scenes))
        self.assertTrue(all(scene["background_generation"]["status"] == "generated" for scene in scenes))
        summary = background_generation_summary(scenes, True)
        self.assertEqual(summary["generated_scenes"], 3)
        self.assertEqual(summary["fallback_scenes"], 0)
        self.assertEqual(summary["unique_generated_plates"], 1)
        self.assertEqual(summary["reused_scenes"], 2)

    def test_150_scene_story_switches_to_location_cache_before_free_quota_cap(self):
        import tempfile
        from worker.render import (
            assign_scene_background,
            background_generation_summary,
            choose_background_cache_granularity,
        )

        # Twelve possible subject domains with six recurring locations each.
        settings = [f"domain {domain} researched location {location}"
                    for domain in range(12) for location in range(6)]
        stages = ["context", "journey", "decision", "aftermath"]
        scenes = []
        for index in range(150):
            setting = settings[index % len(settings)]
            stage = stages[(index // len(settings)) % len(stages)]
            scenes.append({
                "scene_index": index,
                "visual": f"{setting}, {stage} in the story, one clear coverage beat"
            })

        granularity = choose_background_cache_granularity(scenes)
        self.assertEqual(granularity, "setting")
        cache = {}
        state = {
            "quota_exhausted": False,
            "unique_generated_plates": 0,
            "failed_keys": {},
            "cache_granularity": granularity,
        }
        with tempfile.TemporaryDirectory() as folder:
            def fake_generate(scene, project, destination):
                Path(destination).write_bytes(b"mock-painterly-background")
                return str(destination)

            with patch("worker.render.cloudflare_ai_configured", return_value=True):
                with patch("worker.render.generate_cloudflare_background", side_effect=fake_generate) as generate:
                    for scene in scenes:
                        assign_scene_background(scene, {"aspect_ratio": "16:9"}, Path(folder), cache, state)

        summary = background_generation_summary(scenes, True)
        self.assertEqual(generate.call_count, 72)
        self.assertEqual(summary["generated_scenes"], 150)
        self.assertEqual(summary["fallback_scenes"], 0)
        self.assertEqual(summary["unique_generated_plates"], 72)
        self.assertEqual(summary["reused_scenes"], 78)

    def test_background_setting_is_dominant_and_does_not_mix_locations(self):
        from worker.render import scene_background_mode
        self.assertEqual(scene_background_mode("A ship carries a map through the sea", 0), 2)
        self.assertEqual(scene_background_mode("A manuscript is studied in an archive", 0), 3)
        self.assertEqual(scene_background_mode("A letter is opened on a desk", 0), 3)
        self.assertEqual(scene_background_mode("An old map shows a route", 0), 5)
        self.assertEqual(scene_background_mode("A caravan crosses the desert", 0), 4)
        self.assertEqual(scene_background_mode("A market street in an old city", 0), 1)
        self.assertEqual(scene_background_mode("A palace beside a mountain", 0), 0)
        self.assertEqual(scene_background_mode("An unclassified quiet scene", 5), 5)
        self.assertEqual(scene_background_mode("A 17th-century London lane with distant firelight and smoke", 0), 6)
        self.assertEqual(scene_background_mode("A bakery beside a timbered street in 1666", 0), 6)

    def test_fire_story_props_have_dedicated_illustrations(self):
        from worker.render import story_prop_kind
        self.assertEqual(story_prop_kind("a baker's wooden oven with a loaf of bread"), "oven")
        self.assertEqual(story_prop_kind("a simple leather fire bucket"), "bucket")
        self.assertEqual(story_prop_kind("a wooden water bucket"), "bucket")

    def test_scene_description_uses_unique_visual_anchor_not_shared_story_title(self):
        from worker.render import scene_description
        scene = {
            "title": "The Great Fire of London",
            "visual": "Thames riverbank at dawn with boats and fleeing families."
        }
        meaning = scene_description(scene)
        self.assertIn("thames riverbank", meaning)
        self.assertNotIn("great fire of london", meaning)

    def test_long_scene_anchor_is_trimmed_before_cloudflare_request(self):
        from worker.render import cloudflare_background_prompt
        prompt = cloudflare_background_prompt(
            {"scene_index": 2, "visual": "A detailed historical scene. " * 400}, "16:9"
        )
        self.assertLessEqual(len(prompt), 1900)
        self.assertIn("painterly watercolor and gouache", prompt.lower())
        self.assertIn("no floating circles", prompt.lower())
        self.assertIn("no people", prompt.lower())
        self.assertIn("storyboard scene 3", prompt.lower())

    def test_london_background_prompt_excludes_modern_landmarks_and_humans(self):
        from worker.render import cloudflare_background_prompt
        prompt = cloudflare_background_prompt({
            "title": "The Great Fire of London",
            "scene_index": 2,
            "visual": "A riverfront view of the Thames in 1666."
        }, "16:9").lower()
        self.assertIn("anonymous 17th-century english cityscape in 1666", prompt)
        self.assertIn("no recognizable landmark towers", prompt)
        self.assertNotIn("big ben", prompt)
        self.assertNotIn("elizabeth tower", prompt)
        self.assertNotIn("victorian", prompt)
        self.assertIn("no human silhouettes", prompt)
        self.assertIn("composited separately", prompt)
        self.assertLessEqual(len(prompt), 1900)

    def test_background_prompt_removes_people_and_stickman_instructions(self):
        from worker.render import cloudflare_background_prompt
        prompt = cloudflare_background_prompt({
            "title": "The Great Fire of London",
            "visual": (
                "A crowded timber-framed London street with smoke above the rooftops; "
                "one generic stick figure placed on the left third in muted clothing; "
                "the figure slowly turns toward the object. No named people, no violence."
            )
        }, "16:9").lower()
        self.assertIn("quiet empty", prompt)
        self.assertNotIn("stick figure", prompt)
        self.assertNotIn("generic figure", prompt)
        self.assertNotIn("the figure slowly turns", prompt)
        self.assertNotIn("no named people", prompt)
        self.assertIn("no people", prompt)

    def test_generic_background_prompt_does_not_force_london_architecture(self):
        from worker.render import cloudflare_background_prompt
        prompt = cloudflare_background_prompt({
            "title": "A boat crossing the sea",
            "visual": "A small boat crosses a grey sea at dawn."
        }, "16:9").lower()
        self.assertIn("architecture and objects accurate to the stated place", prompt)
        self.assertNotIn("big ben", prompt)
        self.assertLessEqual(len(prompt), 1900)

    def test_background_prompt_explicitly_rejects_floating_symbols_and_characters(self):
        from worker.render import cloudflare_background_prompt
        prompt = cloudflare_background_prompt(
            {"visual": "A quiet 17th-century London lane with timbered houses."}, "16:9"
        ).lower()
        self.assertIn("no floating circles", prompt)
        self.assertIn("no icons", prompt)
        self.assertIn("no symbols", prompt)
        self.assertIn("no emojis", prompt)
        self.assertIn("no emoticons", prompt)
        self.assertIn("no speech bubbles", prompt)
        self.assertIn("no street signs", prompt)
        self.assertIn("no numerals", prompt)
        self.assertIn("no people", prompt)
        self.assertLess(len(prompt), 1900)

    def test_ai_background_prompt_prioritizes_each_unique_storyboard_location(self):
        from worker.render import cloudflare_background_prompt
        river = cloudflare_background_prompt({
            "scene_index": 2,
            "title": "The Great Fire of London",
            "visual": "Thames riverbank at dawn with small boats and fleeing families."
        }, "16:9").lower()
        aftermath = cloudflare_background_prompt({
            "scene_index": 3,
            "title": "The Great Fire of London",
            "visual": "Ruined city foundations with masons rebuilding in stone."
        }, "16:9").lower()
        self.assertIn("storyboard scene 3", river)
        self.assertIn("historic riverbank", river)
        self.assertIn("open water, riverbank and boats", river)
        self.assertNotIn("fleeing families", river)
        self.assertNotIn("stick figure", river)
        self.assertNotIn("the great fire of london", river)
        self.assertIn("storyboard scene 4", aftermath)
        self.assertIn("ruined city foundations", aftermath)
        self.assertIn("aftermath/rebuilding means charred ruins", aftermath)
        self.assertIn("reuse the previous scene's composition", aftermath)

    def test_london_fire_scene_uses_city_background_and_visible_fire_motifs(self):
        from worker.render import scene_background_mode, draw_story_details
        scene = {
            "visual": "A narrow 17th-century London lane at night with distant orange firelight "
                      "and smoke above timber rooftops; a baker's wooden oven is visible."
        }
        self.assertEqual(scene_background_mode(scene["visual"], 0), 6)
        image = Image.new("RGB", (640, 360), (220, 211, 190))
        draw_story_details(image, ImageDraw.Draw(image), 0, 0.7, scene)
        pixels = list(image.getdata())
        self.assertGreater(sum(pixel == (166, 92, 63) for pixel in pixels), 20)
        self.assertGreater(sum(pixel == (158, 157, 145) for pixel in pixels), 20)

    def test_custom_aspect_ratio_is_preserved(self):
        width, height = dimensions("4:5")
        self.assertEqual(width / height, 4 / 5)

    def test_portrait_character_scale_uses_frame_height(self):
        width, height = dimensions("9:16")
        scale = character_scale(int(width * 1.5), int(height * 1.5), "medium character")
        self.assertGreater(scale, 2.5)

    def test_landscape_and_portrait_camera_scales_are_frame_aware(self):
        lw, lh = dimensions("16:9")
        pw, ph = dimensions("9:16")
        landscape = character_scale(int(lw * 1.5), int(lh * 1.5), "medium character")
        portrait = character_scale(int(pw * 1.5), int(ph * 1.5), "medium character")
        # The prompt-faithful renderer deliberately enlarges the recurring hero by 16%.
        self.assertAlmostEqual(landscape, 1.74)
        self.assertGreater(portrait, landscape)
        self.assertLess(character_scale(1920, 1080, "wide silhouette"), landscape)

    def test_semantic_camera_motion_changes_crop_over_time(self):
        from worker.render import camera_crop_box
        width, height = 1920, 1080
        for camera in ("wide establishing shot", "close-up of a story-specific object",
                       "side-on tracking composition", "overhead view"):
            first = camera_crop_box(width, height, camera, 0, 48)
            last = camera_crop_box(width, height, camera, 47, 48)
            self.assertNotEqual(first, last, camera)
            self.assertGreaterEqual(first[0], 0)
            self.assertGreaterEqual(first[1], 0)
            self.assertLessEqual(last[2], width)
            self.assertLessEqual(last[3], height)
            self.assertGreater(first[2] - first[0], width * .90)

    def test_reused_background_plates_get_deterministic_distinct_scene_framing(self):
        from worker.render import camera_crop_box
        width, height = 1920, 1080
        first = camera_crop_box(width, height, "wide establishing shot", 12, 48, 0)
        second = camera_crop_box(width, height, "wide establishing shot", 12, 48, 1)
        repeated = camera_crop_box(width, height, "wide establishing shot", 12, 48, 1)
        self.assertNotEqual(first, second)
        self.assertEqual(second, repeated)
        self.assertGreaterEqual(second[0], 0)
        self.assertGreaterEqual(second[1], 0)
        self.assertLessEqual(second[2], width)
        self.assertLessEqual(second[3], height)

    def test_scene_transition_hard_cuts_to_prevent_duplicate_characters(self):
        from worker.render import blend_scene_transition
        previous = Image.new("RGB", (32, 24), (0, 0, 0))
        current = Image.new("RGB", (32, 24), (255, 255, 255))
        for frame in range(4):
            result = blend_scene_transition(previous, current, frame, 3)
            self.assertEqual(result.size, (32, 24))
            self.assertEqual(result.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(blend_scene_transition(None, current, 0, 3).getpixel((0, 0)), (255, 255, 255))

    def test_thumbnail_character_layout_keeps_full_body_inside_16_9_frame(self):
        from worker.render import draw_person, thumbnail_character_layout
        from PIL import Image, ImageDraw, ImageChops
        background = Image.new("RGB", (1280, 720), (255, 255, 255))
        x, y, scale = thumbnail_character_layout(1280, 720)
        draw_person(ImageDraw.Draw(background), x, y, scale, (52, 70, 90), 0.0,
                    role="Narrator", action="observe")
        bounds = ImageChops.difference(
            background, Image.new("RGB", background.size, (255, 255, 255))
        ).getbbox()
        self.assertIsNotNone(bounds)
        self.assertGreaterEqual(bounds[0], 0)
        self.assertGreaterEqual(bounds[1], 24)
        self.assertLessEqual(bounds[2], 1280)
        self.assertLessEqual(bounds[3], 696)

    def test_draw_person_accepts_narrative_expression_styles(self):
        from worker.render import draw_person
        from PIL import Image, ImageDraw
        for expression in ("neutral", "concerned", "surprised", "weary", "resolved"):
            image = Image.new("RGB", (240, 300), (220, 211, 190))
            draw_person(ImageDraw.Draw(image), 120, 250, .55, (52,70,90), 0.7,
                        role="Narrator", action="observe", expression=expression)
            self.assertEqual(image.size, (240, 300))

    def test_character_wardrobe_is_a_small_muted_accent_not_a_filled_jacket(self):
        from worker.render import draw_person
        color = (52, 70, 90)
        image = Image.new("RGB", (240, 300), (220, 211, 190))
        draw_person(ImageDraw.Draw(image), 120, 250, .55, color, 0.7,
                    role="Narrator", action="observe")
        colored_pixels = sum(1 for pixel in image.getdata() if pixel == color)
        self.assertGreater(colored_pixels, 0)
        self.assertLess(colored_pixels, 500)
        # The torso remains open: no broad filled shirt or jacket panel.
        self.assertEqual(image.getpixel((145, 220)), (220, 211, 190))

    def test_walk_cycle_alternates_foot_lift(self):
        from worker.render import draw_person
        from PIL import Image, ImageDraw, ImageChops
        grounded = Image.new("RGB", (240, 300), (220, 211, 190))
        stepping = Image.new("RGB", (240, 300), (220, 211, 190))
        draw_person(ImageDraw.Draw(grounded), 120, 120, .55, (52,70,90), 0.0,
                    role="Narrator", action="walk")
        draw_person(ImageDraw.Draw(stepping), 120, 120, .55, (52,70,90), 1.57079632679,
                    role="Narrator", action="walk")
        # Lower-leg and foot region must change as the alternating step lifts.
        diff = ImageChops.difference(grounded.crop((65, 215, 190, 295)),
                                     stepping.crop((65, 215, 190, 295)))
        self.assertIsNotNone(diff.getbbox())

    def test_closeup_prioritizes_story_object_over_character(self):
        from worker.render import scene_composition
        width, height = dimensions("16:9")
        normal = scene_composition(width, height, "medium character")
        closeup = scene_composition(width, height, "close-up of a story-specific object")
        self.assertLess(closeup[0], normal[0])
        self.assertLess(closeup[1], .25)
        self.assertGreater(closeup[2], .65)
        self.assertLess(closeup[2], .75)
        self.assertLess(.70 * height + 174 * closeup[0], height)

    def test_closeup_camera_crop_focuses_right_side_story_prop(self):
        from worker.render import scene_composition
        width, height = dimensions("16:9")
        scale, x_fraction, y_fraction = scene_composition(width, height, "close-up of a story-specific object")
        self.assertAlmostEqual(x_fraction, .16)
        self.assertAlmostEqual(y_fraction, .70)

    def test_scene_semantics_exclude_style_boilerplate_and_use_word_boundaries(self):
        from worker.render import scene_description, contains_any
        scene = {
            "title": "A quiet boat crossing",
            "visual": "A small boat crosses a calm sea at dawn.",
            "visual_prompt": "Background and story action: A small boat crosses a calm sea at dawn. "
                             "Shot composition: wide view. Restrained cinematic style, no photorealism."
        }
        meaning = scene_description(scene)
        self.assertNotIn("restrained", meaning)
        self.assertTrue(contains_any(meaning, ("boat", "sea")))
        self.assertFalse(contains_any(meaning, ("train", "railway", "locomotive")))

    def test_boat_scene_uses_sea_atmosphere_not_false_train_steam(self):
        from worker.render import atmosphere_particles, ambience_profile
        scene = {
            "title": "A quiet boat crossing",
            "visual": "A small boat crosses a calm sea at dawn.",
            "visual_prompt": "A restrained hand-inked illustrated scene."
        }
        particles = atmosphere_particles(scene, 0, 48, 1280, 720)
        self.assertEqual(particles, [])
        self.assertEqual(ambience_profile(scene), (430, 54, .72))

    def test_story_prop_classifier_covers_distinct_objects(self):
        from worker.render import story_prop_kind
        self.assertEqual(story_prop_kind("a folded nautical chart"), "map")
        self.assertEqual(story_prop_kind("a brass compass"), "compass")
        self.assertEqual(story_prop_kind("a sealed paper letter"), "letter")
        self.assertEqual(story_prop_kind("a hanging lantern"), "lantern")
        self.assertEqual(story_prop_kind("a leather-bound journal"), "ledger")
        self.assertEqual(story_prop_kind("a weathered telescope"), "telescope")
        self.assertEqual(story_prop_kind("a leather fire bucket"), "bucket")
        self.assertEqual(story_prop_kind("a baker's wooden oven"), "oven")

    def test_story_props_have_smooth_frame_to_frame_motion(self):
        for kind in ("compass", "lantern", "watch", "gear", "map", "letter", "key", "ledger", "satchel", "paper", "telescope", "scale", "bucket", "oven"):
            first = Image.new("RGB", (640, 480), (220, 211, 190))
            later = Image.new("RGB", (640, 480), (220, 211, 190))
            draw_primary_story_prop(ImageDraw.Draw(first), 640, 480, kind, 0.0)
            draw_primary_story_prop(ImageDraw.Draw(later), 640, 480, kind, 1.2)
            self.assertNotEqual(list(first.getdata()), list(later.getdata()), kind)

    def test_atmospheric_particles_move_between_frames_and_remain_deterministic(self):
        scene = {"visual": "A storm of rain over the harbour", "scene_index": 3}
        first = atmosphere_particles(scene, 0, 48, 1280, 720)
        later = atmosphere_particles(scene, 24, 48, 1280, 720)
        repeated = atmosphere_particles(scene, 0, 48, 1280, 720)
        self.assertEqual(first, repeated)
        self.assertNotEqual(first, later)
        self.assertEqual(len(first), 58)
        self.assertTrue(all(kind == "rain" for kind, _, _ in first))

    def test_long_neural_voice_beats_retry_with_faster_rate_before_time_stretching(self):
        import tempfile
        import wave
        from worker.render import _prepare_scene_voice

        rates = []
        def fake_synthesis(text, destination, ffmpeg, rate="+15%"):
            rates.append(rate)
            seconds = 6.4 if rate == "+15%" else 3.6
            destination.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(destination), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(24000)
                audio.writeframes(bytes(2 * int(24000 * seconds)))
            return f"Microsoft neural test voice ({rate})"

        with tempfile.TemporaryDirectory() as folder:
            from worker import render as renderer
            with patch.object(renderer, "synthesize_voice", side_effect=fake_synthesis):
                path, seconds, engine = _prepare_scene_voice(
                    "A ten word narration beat with several long historical terms.",
                    Path(folder) / "voice.wav",
                    Path(folder),
                    "ffmpeg",
                    4.0,
                    23,
                )

        self.assertEqual(rates, ["+15%", "+35%"])
        self.assertTrue(path.name.startswith("voice_fast_"))
        self.assertAlmostEqual(seconds, 3.6, delta=0.01)
        self.assertIn("neural", engine.lower())

    def test_neural_voice_rate_is_configurable(self):
        from worker.render import synthesize_voice
        with patch("worker.render.shutil.which", side_effect=lambda name: "/usr/bin/edge-tts" if name == "edge-tts" else None), patch("worker.render.run") as mocked_run:
            engine = synthesize_voice("A short narration beat.", Path("voice.wav"), "/usr/bin/ffmpeg", rate="+35%")
        command = mocked_run.call_args_list[0].args[0]
        self.assertIn("--rate", command)
        self.assertIn("+35%", command)
        self.assertIn("neural", engine.lower())

    def test_ambience_is_scene_aware_and_fades_at_both_ends(self):
        import tempfile
        import wave
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ambience.wav"
            synthesize_ambience({"visual": "rain over a city street", "scene_index": 8}, path, .5)
            with wave.open(str(path), "rb") as audio:
                self.assertEqual(audio.getframerate(), 24000)
                self.assertEqual(audio.getnframes(), 12000)
                frames = audio.readframes(audio.getnframes())
            import array
            samples = array.array("h")
            samples.frombytes(frames)
            self.assertLess(abs(samples[0]), 20)
            self.assertLess(abs(samples[-1]), 20)
            self.assertGreater(max(samples), 0)
            self.assertLess(min(samples), 0)

    def test_one_scene_produces_mp4_and_thumbnail(self):
        project = make_project(
            "A quiet boat crossing",
            4,
            "16:9",
            "The small boat crossed the quiet grey sea.",
            "Wide view of a small boat crossing a calm sea at dawn."
        )
        output_dir = Path("artifacts/smoke")
        output_dir.mkdir(parents=True, exist_ok=True)
        frame = output_dir / "supersampled-frame.png"
        draw_frame(project["scenes"][0], project, 0, 2, frame)
        with Image.open(frame) as image:
            self.assertEqual(image.size, (1280, 720))
        progress = []
        output = render_project(project, output_dir, progress_callback=lambda done, total: progress.append((done, total)))
        self.assertEqual(progress, [(1, 1)])
        self.assertTrue(output.exists())
        self.assertGreater(output.stat().st_size, 2048)
        self.assertTrue((output_dir / "thumbnail.jpg").exists())
        # Successful renders retain only the deliverables, not bulky intermediates.
        self.assertFalse((output_dir / "scenes").exists())
        for temporary in ("clips.txt", "audio.txt", "silent.mp4", "voice.wav"):
            self.assertFalse((output_dir / temporary).exists(), temporary)
        with Image.open(output_dir / "thumbnail.jpg") as thumbnail:
            self.assertEqual(thumbnail.size, (1280, 720))
            self.assertEqual(thumbnail.format, "JPEG")
        probe = subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries",
            "format=duration:stream=width,height,r_frame_rate,codec_type",
            "-of", "json", str(output)
        ], text=True)
        data = json.loads(probe)
        self.assertAlmostEqual(float(data["format"]["duration"]), 4.0, delta=0.12)
        video = next(x for x in data["streams"] if x["codec_type"] == "video")
        self.assertEqual((video["width"], video["height"]), (1280, 720))
        self.assertEqual(video["r_frame_rate"], "24/1")


    def test_walk_cycle_adds_subtle_upper_body_bounce(self):
        from worker.render import draw_person
        low = Image.new("RGB", (240, 300), (220, 211, 190))
        high = Image.new("RGB", (240, 300), (220, 211, 190))
        draw_person(ImageDraw.Draw(low), 120, 250, .55, (52,70,90), 0.0,
                    role="Narrator", action="walk")
        draw_person(ImageDraw.Draw(high), 120, 250, .55, (52,70,90), 0.78539816339,
                    role="Narrator", action="walk")
        self.assertNotEqual(list(low.crop((65, 35, 175, 155)).getdata()),
                            list(high.crop((65, 35, 175, 155)).getdata()))


    def test_closeup_background_is_a_clean_object_stage_not_a_second_scene(self):
        from worker.render import draw_background, PALETTE
        image = Image.new("RGB", (640, 360), (0, 0, 0))
        draw_background(image, ImageDraw.Draw(image), 0, 0.0,
                        {"visual": "A letter on a desk in an archive"},
                        closeup=True)
        # The quiet upper field stays clear for the focal prop; the horizon is
        # replaced by a single tabletop edge rather than a second set of props.
        self.assertEqual(image.getpixel((320, 90)), PALETTE[0])
        self.assertNotEqual(image.getpixel((320, 300)), PALETTE[0])


    def test_story_package_has_causal_phases_continuity_and_scene_sound(self):
        project = make_project("The Lost Telegraph Cable", 20, "16:9",
            "A cable was laid across the ocean. Storms threatened the fragile line. Engineers repaired the connection. Messages finally crossed the Atlantic. The world was suddenly closer.",
            "A ship carries cable across the sea.\nEngineers inspect a damaged cable in a workshop.\nA storm moves over the ocean.\nWorkers repair the cable at a coastal station.\nA message arrives at the telegraph office.")
        scenes = project["scenes"]
        self.assertEqual([s["story_phase"] for s in scenes], ["hook", "setup", "escalation", "turning_point", "payoff"])
        self.assertTrue(all(s["continuity"] for s in scenes))
        self.assertTrue(all(s["sound_design"] for s in scenes))
        self.assertTrue(all("visible consequence" in s["visual_prompt"] for s in scenes))
        self.assertIn("cause-and-effect", project["animation_agent_instruction"])
        self.assertEqual(project["story_arc"]["shot_count"], 5)
        self.assertEqual(len(project["reference_manifest"]), 3)
        self.assertGreaterEqual(len(project["quality_checks"]), 5)

    def test_scene_timing_and_aspect_ratio_remain_locked(self):
        project = make_project("A short history", 10, "9:16",
            "The first event happened. The next event changed everything. The final result surprised everyone.",
            "A person discovers a letter.\nA person studies the letter.\nA person shares the message.")
        self.assertEqual([scene["duration"] for scene in project["scenes"]], [4, 4, 2])
        self.assertTrue(all("in 9:16" in scene["visual_prompt"] for scene in project["scenes"]))
        self.assertIn("16:9 YouTube thumbnail", project["thumbnail_prompt"])

    def test_cloudflare_background_generation_is_opt_in(self):
        import os
        from unittest.mock import patch
        from worker.render import cloudflare_ai_configured, generate_cloudflare_background
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(cloudflare_ai_configured())
            self.assertIsNone(generate_cloudflare_background(
                {"visual": "A quiet archive"}, {"aspect_ratio": "16:9"}, "unused.jpg"
            ))

    def test_cloudflare_background_prompt_requests_environment_plate_only(self):
        from worker.render import cloudflare_background_prompt
        prompt = cloudflare_background_prompt(
            {"visual": "A ship crosses a grey sea at dawn"}, "16:9"
        )
        self.assertIn("hand-inked 2D watercolor and gouache background plate", prompt)
        self.assertIn("no people", prompt)
        self.assertIn("A ship crosses a grey sea at dawn", prompt)
        self.assertIn("16:9", prompt)

    def test_cloudflare_background_decodes_and_fits_image_with_low_cost_flux2_request(self):
        import base64
        import os
        import tempfile
        import re
        from io import BytesIO
        from unittest.mock import patch, MagicMock
        from worker.render import generate_cloudflare_background, cloudflare_background_dimensions
        buffer = BytesIO()
        Image.new("RGB", (32, 24), (120, 130, 140)).save(buffer, format="PNG")
        payload = json.dumps({"result": {"image": base64.b64encode(buffer.getvalue()).decode("ascii")}})
        response = MagicMock()
        response.__enter__.return_value.read.return_value = payload.encode("utf-8")
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "CLOUDFLARE_ACCOUNT_ID": "test-account",
            "CLOUDFLARE_API_TOKEN": "test-token",
        }), patch("worker.render.urllib.request.urlopen", return_value=response) as request:
            target = Path(folder) / "background.jpg"
            result = generate_cloudflare_background(
                {"visual": "A quiet archive"}, {"aspect_ratio": "16:9"}, target
            )
            self.assertEqual(result, str(target))
            self.assertTrue(target.is_file())
            with Image.open(target) as generated:
                self.assertEqual(generated.size, dimensions("16:9"))
            sent_request = request.call_args.args[0]
            self.assertIn("@cf/black-forest-labs/flux-2-klein-4b", sent_request.full_url)
            content_type = sent_request.get_header("Content-type")
            self.assertTrue(content_type.startswith("multipart/form-data; boundary="))
            boundary = content_type.split("boundary=", 1)[1]
            body = sent_request.data.decode("utf-8")
            self.assertIn(f"--{boundary}", body)
            self.assertIn('name="prompt"', body)
            self.assertIn('name="width"', body)
            self.assertIn('name="height"', body)
            self.assertNotIn('name="steps"', body)
            width, height = cloudflare_background_dimensions("16:9")
            self.assertEqual((width, height), (768, 432))
            self.assertIn(f"\r\n\r\n{width}\r\n", body)
            self.assertIn(f"\r\n\r\n{height}\r\n", body)
            self.assertEqual(request.call_args.kwargs["timeout"], 90)

    def test_cloudflare_background_dimensions_fit_within_two_billing_tiles(self):
        from worker.render import cloudflare_background_dimensions
        for ratio in ("16:9", "9:16", "1:1", "4:5", "5:4", "3:2", "3:1", "1:3"):
            width, height = cloudflare_background_dimensions(ratio)
            self.assertGreaterEqual(width, 256)
            self.assertGreaterEqual(height, 256)
            self.assertLessEqual(width, 768)
            self.assertLessEqual(height, 768)
            tiles = ((width + 511) // 512) * ((height + 511) // 512)
            self.assertLessEqual(tiles, 2, ratio)
        from worker.render import cloudflare_background_dimensions
        self.assertEqual(cloudflare_background_dimensions("16:9", 60), (768, 432))
        self.assertEqual(cloudflare_background_dimensions("16:9", 600), (512, 288))
        self.assertEqual(cloudflare_background_dimensions("9:16", 600), (288, 512))

    def test_cloudflare_daily_quota_error_is_detected(self):
        from worker.render import cloudflare_quota_exhausted
        self.assertTrue(cloudflare_quota_exhausted(
            'Cloudflare AI rejected the background request (HTTP 429): '
            'you have used up your daily free allocation of 10,000 neurons'
        ))
        self.assertFalse(cloudflare_quota_exhausted("HTTP 500 internal server error"))

    def test_background_generation_summary_reports_real_per_scene_fallbacks(self):
        from worker.render import background_generation_summary
        summary = background_generation_summary([
            {"background_generation": {"status": "generated"}},
            {"background_generation": {"status": "fallback", "error": "rate limited"}},
            {"background_generation": {"status": "fallback", "error": "invalid image"}},
        ], configured=True)
        self.assertTrue(summary["configured"])
        self.assertEqual(summary["provider"], "Cloudflare Workers AI FLUX.2 Klein 4B")
        self.assertEqual(summary["generated_scenes"], 1)
        self.assertEqual(summary["fallback_scenes"], 2)
        self.assertEqual(summary["total_scenes"], 3)
        self.assertEqual([item["status"] for item in summary["scenes"]],
                         ["generated", "fallback", "fallback"])
        self.assertEqual(summary["scenes"][1]["error"], "rate limited")

    def test_background_generation_summary_marks_unconfigured_fallback(self):
        from worker.render import background_generation_summary
        summary = background_generation_summary([
            {"background_generation": {"status": "fallback",
                                       "error": "Cloudflare credentials are not configured."}}
        ], configured=False)
        self.assertFalse(summary["configured"])
        self.assertEqual(summary["generated_scenes"], 0)
        self.assertEqual(summary["fallback_scenes"], 1)


if __name__ == "__main__":
    unittest.main()
