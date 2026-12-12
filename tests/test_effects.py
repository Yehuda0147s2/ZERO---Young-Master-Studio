"""FFmpeg filter, encoder, audio graph and yt-dlp argument tests."""

from __future__ import annotations

import unittest

from processing.audio import build_audio_plan, extract_audio_args
from processing.config import Config
from processing.downloader import (
    build_ffmpeg_section_args,
    build_ytdlp_args,
    looks_like_media_file,
)
from processing.editor import video_encoder_args
from processing.effects import (
    atempo_chain,
    easing_expression,
    fade_filters,
    frames_for,
    title_fade_filters,
    zoompan_filter,
)
from processing.environment import Binaries
from processing.utils import ZeroError


class EffectTests(unittest.TestCase):
    def test_zoompan_filter(self):
        filters = zoompan_filter(width=1080, height=1920, fps=30, frames=90, zoom=0.06)
        self.assertEqual(len(filters), 2)
        self.assertTrue(filters[0].startswith("zoompan="))
        self.assertIn("d=1:s=1080x1920:fps=30", filters[0])
        self.assertIn("1+0.0600*", filters[0])
        self.assertEqual(filters[1], "setsar=1")

    def test_zoom_zero_is_noop(self):
        self.assertEqual(zoompan_filter(width=1080, height=1920, fps=30, frames=90, zoom=0), [])

    def test_zoompan_requires_positive_frames(self):
        with self.assertRaises(ZeroError):
            zoompan_filter(width=1080, height=1920, fps=30, frames=0, zoom=0.1)

    def test_zoom_out_mode(self):
        filters = zoompan_filter(width=1080, height=1920, fps=30, frames=30, zoom=0.1, mode="out")
        self.assertIn("1+0.1000*(1-(", filters[0])

    def test_easing_expressions(self):
        self.assertEqual(easing_expression("linear"), "p")
        self.assertIn("pow(", easing_expression("ease_in"))
        self.assertIn("1-pow(1-(", easing_expression("ease_out"))
        self.assertIn("3-2*", easing_expression("ease_in_out"))
        self.assertIn("cos(", easing_expression("breathing"))
        with self.assertRaises(ZeroError):
            easing_expression("bogus")

    def test_fades_are_clamped_for_short_clips(self):
        filters = fade_filters(0.1, 0.3, 0.3)
        self.assertEqual(filters, ["fade=t=in:st=0:d=0.05", "fade=t=out:st=0.05:d=0.05"])

    def test_fades_regular(self):
        self.assertEqual(
            fade_filters(10, 0.5, 1.0, ),
            ["fade=t=in:st=0:d=0.5", "fade=t=out:st=9:d=1"],
        )

    def test_zero_fades_are_omitted(self):
        self.assertEqual(fade_filters(10, 0, 0), [])

    def test_title_fades_add_alpha(self):
        filters = title_fade_filters(5, 0.4, 0.4)
        self.assertEqual(
            filters,
            ["fade=t=in:st=0:d=0.4:alpha=1", "fade=t=out:st=4.6:d=0.4:alpha=1"],
        )

    def test_atempo_chain_stays_in_range(self):
        self.assertEqual(atempo_chain(4.0), ["atempo=2.0", "atempo=2"])
        self.assertEqual(atempo_chain(0.25), ["atempo=0.5", "atempo=0.5"])
        self.assertEqual(atempo_chain(1.5), ["atempo=1.5"])
        for value in (0.25, 0.5, 1.0, 1.9, 2.1, 3.7, 4.0):
            for part in atempo_chain(value):
                factor = float(part.split("=")[1])
                self.assertGreaterEqual(factor, 0.5)
                self.assertLessEqual(factor, 2.0)

    def test_frames_for(self):
        self.assertEqual(frames_for(2.0, 30), 60)
        self.assertEqual(frames_for(0.0, 24), 1)


class EncoderTests(unittest.TestCase):
    def setUp(self):
        self.config = Config.from_defaults(".")

    def test_libx264_default(self):
        args = video_encoder_args(self.config)
        self.assertEqual(args[:2], ["-c:v", "libx264"])
        self.assertIn("-crf", args)
        self.assertIn("20", args)

    def test_hardware_encoders(self):
        cases = {
            "h264_nvenc": ("-cq",),
            "h264_qsv": ("-global_quality",),
            "h264_amf": ("-qp_i", "-qp_p"),
        }
        for codec, markers in cases.items():
            with self.subTest(codec=codec):
                self.config.set("video.codec", codec)
                args = video_encoder_args(self.config)
                self.assertIn(codec, args)
                for marker in markers:
                    self.assertIn(marker, args)

    def test_invalid_codec_raises(self):
        self.config.set("video.codec", "mpeg2video")
        with self.assertRaises(ZeroError):
            video_encoder_args(self.config)


class AudioPlanTests(unittest.TestCase):
    def setUp(self):
        self.config = Config.from_defaults(".")

    def test_silent_bed_when_no_source_audio(self):
        plan = build_audio_plan(self.config, 5.0, has_source_audio=False, music_present=False)
        self.assertFalse(plan.has_source_audio)
        self.assertEqual(plan.output_label, "aout")
        self.assertTrue(any("anullsrc" in part for part in plan.filters))
        self.assertTrue(plan.filters[-1].endswith("[aout]"))
        self.assertTrue(any("loudnorm" in part for part in plan.filters))

    def test_source_audio_and_music(self):
        plan = build_audio_plan(self.config, 5.0, has_source_audio=True, music_present=True, music_input_index=1)
        self.assertTrue(plan.music)
        self.assertTrue(any("amix=inputs=2" in part for part in plan.filters))
        self.assertTrue(any("[1:a]" in part for part in plan.filters))
        self.assertTrue(any("volume=" in part for part in plan.filters))

    def test_normalisation_can_be_disabled(self):
        self.config.set("audio.normalize", False)
        plan = build_audio_plan(self.config, 2.0, has_source_audio=True, music_present=False)
        self.assertFalse(plan.normalize)
        self.assertFalse(any("loudnorm" in part for part in plan.filters))

    def test_extract_audio_args(self):
        args = extract_audio_args("ffmpeg", "in.mp4", 1.25, 3.0, "out.wav")
        self.assertIn("-vn", args)
        self.assertIn("16000", args)
        self.assertEqual(args[args.index("-ss") + 1], "1.250")
        self.assertEqual(args[args.index("-t") + 1], "3.000")
        self.assertEqual(args[-1], "out.wav")


class DownloadArgsTests(unittest.TestCase):
    def make_clip(self, **kwargs):
        from processing.config import Clip

        data = {
            "index": 1, "name": "Chase", "title": "Chase", "category": "GAMING",
            "start": 75.0, "end": 105.0, "rights": "owned",
            "url": "https://www.youtube.com/watch?v=abc123",
        }
        data.update(kwargs)
        return Clip(**data)

    def test_download_section_args(self):
        clip = self.make_clip()
        args = build_ytdlp_args(Binaries(ytdlp=["yt-dlp"]), clip, "out.%(ext)s")
        self.assertEqual(args[0], "yt-dlp")
        self.assertIn("--download-sections", args)
        self.assertEqual(args[args.index("--download-sections") + 1], "*00:01:15.000-00:01:45.000")
        self.assertIn("--no-playlist", args)
        self.assertEqual(args[-2:], ["--", clip.url])
        # never a shell string: every token is a separate argument
        self.assertTrue(all(isinstance(token, str) for token in args))

    def test_sequential_fallback_reads_forward(self):
        clip = self.make_clip(url="https://upload.wikimedia.org/example/clip.1080p.vp9.webm")
        args = build_ffmpeg_section_args(Binaries(ffmpeg="ffmpeg"), clip, "out.mp4")
        self.assertEqual(args[0], "ffmpeg")
        # -ss/-t after -i keep the HTTP read sequential (no range-seek burst).
        self.assertLess(args.index("-i"), args.index("-ss"))
        self.assertEqual(args[args.index("-ss") + 1], "75.000")
        self.assertEqual(args[args.index("-t") + 1], "30.000")
        self.assertEqual(args[-1], "out.mp4")
        self.assertNotIn("--download-sections", args)

    def test_detects_direct_media_urls(self):
        self.assertTrue(looks_like_media_file("https://host/file.webm?x=1"))
        self.assertTrue(looks_like_media_file("https://host/file.mp4"))
        self.assertFalse(looks_like_media_file("https://www.youtube.com/watch?v=abc"))

    def test_missing_ytdlp_raises(self):
        with self.assertRaises(ZeroError):
            build_ytdlp_args(Binaries(ytdlp=None), self.make_clip(), "out.%(ext)s")

    def test_clip_without_url_raises(self):
        clip = self.make_clip(url=None)
        with self.assertRaises(ZeroError):
            build_ytdlp_args(Binaries(ytdlp=["yt-dlp"]), clip, "out.%(ext)s")


if __name__ == "__main__":
    unittest.main()
