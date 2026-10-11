"""Tests for the Customizer: sections, sanitising, CSS output and every extension hook."""

import unittest
from unittest import mock

from cookie.hooks import hooks
from modules.admin import customizer


class FakeSetting:
    store: dict = {}

    @classmethod
    def get_value(cls, key, default=None):
        return cls.store.get(key, default)

    @classmethod
    def set_value(cls, key, value, group="general"):
        cls.store[key] = value


class CustomizerTests(unittest.TestCase):
    def setUp(self):
        FakeSetting.store = {}
        patcher = mock.patch.object(customizer, "Setting", FakeSetting)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._hooks = (dict(hooks._hooks), dict(hooks._filters))
        self.addCleanup(self._restore)

    def _restore(self):
        hooks._hooks.clear(); hooks._hooks.update(self._hooks[0])
        hooks._filters.clear(); hooks._filters.update(self._hooks[1])

    def test_builtin_sections_match_wordpress_layout(self):
        titles = [s["title"] for s in customizer.get_sections()]
        for wanted in ("Site Identity", "Colors", "Header Image", "Background Image", "Menus", "Widgets",
                       "Footer Copyright Text", "Additional CSS"):
            self.assertIn(wanted, titles)

    def test_save_validates_and_stores(self):
        values, errors = customizer.save({"cz_accent": "#d6246e", "site_name": " Clinic "})
        self.assertEqual(errors, [])
        self.assertEqual(FakeSetting.store["cz_accent"], "#d6246e")
        self.assertEqual(FakeSetting.store["site_name"], "Clinic")
        _values, errors = customizer.save({"cz_accent": "red", "cz_bg_image": "javascript:alert(1)"})
        self.assertEqual(len(errors), 2)
        self.assertNotIn("cz_bg_image", FakeSetting.store)

    def test_checkbox_unchecked_clears(self):
        FakeSetting.store["cz_header_image_hide"] = "1"
        customizer.save({})
        self.assertEqual(FakeSetting.store["cz_header_image_hide"], "")

    def test_css_output(self):
        css = customizer.build_css({"cz_accent": "#112233", "cz_header_bg": "#000", "cz_bg_image": "/a.png",
                                    "cz_bg_preset": "fit", "cz_bg_position": "top left",
                                    "cz_custom_css": "</style>x"})
        self.assertIn("--accent:#112233", css)
        self.assertIn("background-color:#000", css)
        self.assertIn("contain", css)
        self.assertIn("top left", css)
        self.assertNotIn("</style>", css)

    def test_preview_ignores_invalid_and_does_not_save(self):
        values = customizer.preview_values({"cz_accent": "#abc", "cz_bg_color": "nope"})
        self.assertEqual(values["cz_accent"], "#abc")
        self.assertEqual(values["cz_bg_color"], "")
        self.assertEqual(FakeSetting.store, {})

    def test_hooks_and_filters_customise_everything(self):
        seen = []

        @hooks.filter("customizer.sections")
        def add_section(sections, request):
            sections.append(customizer.section("social", "Social", [customizer.control("cz_twitter", "Twitter")]))
            return [s for s in sections if s["id"] != "css"]

        @hooks.filter("customizer.controls")
        def add_control(controls, section_id, request):
            if section_id == "footer":
                controls.append(customizer.control("cz_credit", "Credit"))
            return controls

        @hooks.filter("customizer.sanitize")
        def upper(value, ctrl):
            return value.upper() if ctrl["key"] == "cz_twitter" else value

        @hooks.filter("customizer.css")
        def extra_css(css, values):
            return css + "\n/*extra*/"

        @hooks.filter("customizer.fonts")
        def more_fonts(fonts):
            fonts["fancy"] = ("Fancy", "Fancy,serif")
            return fonts

        @hooks.filter("customizer.context")
        def ctx(ctx, values):
            ctx["twitter"] = values.get("cz_twitter")
            return ctx

        hooks.add_hook("customizer.before_save", lambda values, request: seen.append("before"))
        hooks.add_hook("customizer.saved", lambda values, request: seen.append("saved"))

        ids = [s["id"] for s in customizer.get_sections()]
        self.assertIn("social", ids)
        self.assertNotIn("css", ids)
        self.assertIn("cz_credit", [c["key"] for c in customizer.all_controls()])
        customizer.save({"cz_twitter": "abc", "cz_body_font": "fancy"})
        self.assertEqual(FakeSetting.store["cz_twitter"], "ABC")
        self.assertEqual(seen, ["before", "saved"])
        self.assertIn("/*extra*/", customizer.build_css())
        self.assertIn("font-family:Fancy,serif", customizer.build_css())
        self.assertEqual(customizer.template_context({})["twitter"], "ABC")

    def test_sanitize_filter_can_reject(self):
        @hooks.filter("customizer.sanitize")
        def reject(value, ctrl):
            if ctrl["key"] == "site_name" and "bad" in value:
                raise ValueError("Site Title: no bad words.")
            return value

        _values, errors = customizer.save({"site_name": "so bad"})
        self.assertEqual(errors, ["Site Title: no bad words."])

    def test_head_and_icon(self):
        self.assertIn('rel="icon"', customizer.head_html({"cz_site_icon": "/i.png"}))
        self.assertEqual(customizer.head_html({"cz_site_icon": "javascript:x"}), "")


if __name__ == "__main__":
    unittest.main()
