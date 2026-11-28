"""Offline viewport recovery using real Selenium W3C wheel serialization.

Only DOM geometry and the browser's scrolling response are simulated. These
tests do not start Chrome, contact the bank, or enter credentials.
"""
from contextlib import ExitStack, contextmanager
import math
import unittest
from unittest.mock import MagicMock, patch

from selenium.webdriver.remote.webelement import WebElement

from simple_bank_korea.ibk import keypad
from simple_bank_korea.ibk.errors import BrowserInteractionError
from tests_offline.test_ibk_browser import FakeClock


class ScrollSimulation:
    def __init__(self, *, rect=(428.998, 565.999, 248.998, 192.999),
                 viewport=(1280, 720), wheel_fraction=1.0, initial_scroll_moves=False):
        self.rect = tuple(rect)
        self.viewport = viewport
        self.wheel_fraction = wheel_fraction
        self.initial_scroll_moves = initial_scroll_moves
        self.clock = FakeClock()
        self.driver = MagicMock()
        self.driver.execute.side_effect = self.execute
        self.driver.execute_script.side_effect = self.observe
        self.panel = WebElement(self.driver, "birthday-panel")
        self.payloads = []

    def geometry(self, *_):
        x, y, width, height = self.rect
        vw, vh = self.viewport
        return self.rect, x >= 0 and y >= 0 and x + width <= vw and y + height <= vh

    def observe(self, script, panel):
        if "IBK keypad wheel observation" not in script or panel is not self.panel:
            raise AssertionError("Unexpected DOM observation")
        x, y, width, height = self.rect
        vw, vh = self.viewport
        origin_x = math.floor((max(0, x) + min(vw, x + width)) / 2)
        origin_y = math.floor((max(0, y) + min(vh, y + height)) / 2)
        return [x, y, width, height, vw, vh, origin_x, origin_y, True]

    def execute(self, command, payload):
        if command != "actions":
            raise AssertionError("Only W3C wheel actions are allowed")
        self.payloads.append(payload)
        for source in payload["actions"]:
            if source["type"] != "wheel":
                raise AssertionError("Viewport recovery must not press keys or buttons")
            for action in source["actions"]:
                if action["type"] != "scroll":
                    raise AssertionError("Unexpected wheel action")
                dx, dy = action["deltaX"], action["deltaY"]
                x, y, width, height = self.rect
                if dx or dy:
                    self.rect = (x - dx * self.wheel_fraction,
                                 y - dy * self.wheel_fraction, width, height)
                elif self.initial_scroll_moves:
                    self.rect = (x, 100, width, height)
        return {"value": None}

    def scrolls(self):
        return [action for payload in self.payloads for source in payload["actions"]
                for action in source["actions"]]

    @contextmanager
    def running(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(keypad, "_geometry", side_effect=self.geometry))
            stack.enter_context(patch.object(keypad.time, "monotonic", side_effect=self.clock.now))
            stack.enter_context(patch.object(keypad.time, "sleep", side_effect=self.clock.sleep))
            yield self


class PanelViewportTests(unittest.TestCase):
    def test_already_visible_panel_does_not_scroll(self):
        with ScrollSimulation(rect=(100, 200, 249, 193)).running() as simulation:
            result = keypad._ensure_panel_visible(simulation.driver, simulation.panel)
        self.assertEqual(result, (100, 200, 249, 193))
        simulation.driver.execute.assert_not_called()
        simulation.driver.execute_script.assert_not_called()

    def test_partial_birthday_panel_uses_nonzero_viewport_wheel_after_zero_delta(self):
        with ScrollSimulation().running() as simulation:
            result = keypad._ensure_panel_visible(simulation.driver, simulation.panel)
        scrolls = simulation.scrolls()
        self.assertEqual(len(scrolls), 2)
        self.assertEqual(scrolls[0]["origin"],
                         {"element-6066-11e4-a52e-4f735466cecf": "birthday-panel"})
        self.assertEqual((scrolls[0]["deltaX"], scrolls[0]["deltaY"]), (0, 0))
        self.assertEqual(scrolls[1]["origin"], "viewport")
        self.assertEqual((scrolls[1]["x"], scrolls[1]["y"]), (553, 642))
        self.assertEqual((scrolls[1]["deltaX"], scrolls[1]["deltaY"]), (0, 47))
        self.assertEqual(result, simulation.rect)
        self.assertTrue(simulation.geometry()[1])
        self.assertGreaterEqual(simulation.clock.value, 0.1)

    def test_original_scroll_success_needs_no_extra_wheel(self):
        with ScrollSimulation(initial_scroll_moves=True).running() as simulation:
            result = keypad._ensure_panel_visible(simulation.driver, simulation.panel)
        self.assertEqual(result[1], 100)
        self.assertEqual(len(simulation.scrolls()), 1)
        simulation.driver.execute_script.assert_not_called()

    def test_no_scroll_progress_stops_without_repeated_wheel_attempts(self):
        with ScrollSimulation(wheel_fraction=0).running() as simulation:
            with self.assertRaisesRegex(BrowserInteractionError, "숫자 키패드 전체가 화면 안에"):
                keypad._ensure_panel_visible(simulation.driver, simulation.panel)
        self.assertEqual(len(simulation.scrolls()), 2)
        self.assertLessEqual(simulation.clock.value, 1.3)

    def test_insufficient_scroll_progress_is_bounded_to_two_explicit_wheels(self):
        with ScrollSimulation(wheel_fraction=0.1).running() as simulation:
            with self.assertRaises(BrowserInteractionError):
                keypad._ensure_panel_visible(simulation.driver, simulation.panel)
        self.assertEqual(len(simulation.scrolls()), 3)
        self.assertFalse(simulation.geometry()[1])
        self.assertLessEqual(simulation.clock.value, 2.0)

    def test_unusable_viewport_does_not_send_explicit_wheel(self):
        with ScrollSimulation(viewport=(1280, 180)).running() as simulation:
            with self.assertRaises(BrowserInteractionError):
                keypad._ensure_panel_visible(simulation.driver, simulation.panel)
        self.assertEqual(len(simulation.scrolls()), 1)

    def test_settling_waits_for_two_matching_geometry_observations(self):
        clock = FakeClock()
        outside = ((429, 566, 249, 193), False)
        inside = ((429, 519, 249, 193), True)
        with patch.object(keypad, "_geometry", side_effect=[outside, inside, inside]) as geometry, \
                patch.object(keypad.time, "monotonic", side_effect=clock.now), \
                patch.object(keypad.time, "sleep", side_effect=clock.sleep):
            result = keypad._settled_geometry(MagicMock(), MagicMock())
        self.assertEqual(result, inside)
        self.assertEqual(geometry.call_count, 3)
        self.assertGreaterEqual(clock.value, 0.1)

    def test_continuously_moving_panel_hits_settle_deadline_without_more_input(self):
        clock = FakeClock()
        observations = 0

        def moving(*_):
            nonlocal observations
            observations += 1
            return (429, 500 + observations, 249, 193), True

        driver = MagicMock()
        with patch.object(keypad, "_geometry", side_effect=moving), \
                patch.object(keypad.time, "monotonic", side_effect=clock.now), \
                patch.object(keypad.time, "sleep", side_effect=clock.sleep):
            with self.assertRaisesRegex(BrowserInteractionError, "화면 위치가 안정되지"):
                keypad._settled_geometry(driver, WebElement(driver, "birthday-panel"))
        self.assertLessEqual(clock.value, 0.6)
        self.assertLessEqual(observations, 15)
        driver.execute.assert_not_called()


class WheelAdjustmentTests(unittest.TestCase):
    def test_positive_and_negative_overflow_use_visible_viewport_origin(self):
        cases = (
            ([429, 566, 249, 193, 1280, 720, 553, 643, True], (553, 643, 0, 47)),
            ([100, -20, 249, 193, 1280, 720, 224, 86, True], (224, 86, 0, -28)),
            ([1200, 100, 249, 193, 1280, 720, 1240, 196, True], (1240, 196, 177, 0)),
            ([-20, 100, 249, 193, 1280, 720, 114, 196, True], (114, 196, -28, 0)),
            ([1200, 650, 249, 193, 1280, 720, 1240, 685, True], (1240, 685, 177, 131)),
        )
        for observation, expected in cases:
            driver = MagicMock()
            driver.execute_script.return_value = observation
            panel = WebElement(driver, "birthday-panel")
            with self.subTest(observation=observation):
                self.assertEqual(keypad._wheel_adjustment(driver, panel), expected)
            self.assertIn("IBK keypad wheel observation", driver.execute_script.call_args.args[0])
            self.assertEqual(driver.execute_script.call_args.args[1:], (panel,))
            driver.execute.assert_not_called()

    def test_malformed_observations_fail_without_wheel_or_raw_payload(self):
        valid = [429, 566, 249, 193, 1280, 720, 553, 643, True]
        private = "synthetic-private-browser-payload"
        observations = ([], valid[:-1], private, [*valid[:-1], 1],
                        [float("nan"), *valid[1:]],
                        [429, 566, 249, 193, float("inf"), 720, 553, 643, True],
                        [429, 566, 260, 193, 1280, 720, 553, 643, True])
        for observation in observations:
            driver = MagicMock()
            driver.execute_script.return_value = observation
            with self.subTest(observation=observation), self.assertRaises(BrowserInteractionError) as caught:
                keypad._wheel_adjustment(driver, WebElement(driver, "birthday-panel"))
            self.assertNotIn(private, str(caught.exception))
            driver.execute.assert_not_called()

    def test_obscured_disjoint_and_oversized_observations_do_not_produce_wheel(self):
        observations = (None,
                        [429, 566, 249, 193, 1280, 720, 553, 643, False],
                        [429, 566, 249, 193, 200, 720, 100, 643, True],
                        [429, 566, 249, 193, 1280, 180, 553, 100, True],
                        [1300, 566, 249, 193, 1280, 720, 100, 643, True],
                        [429, 800, 249, 193, 1280, 720, 553, 643, True],
                        [429, 566, 249, 193, 1280, 720, -1, 643, True],
                        [429, 566, 249, 193, 1280, 720, 553, 720, True],
                        [429, 566, 249, 193, 1280, 720, 553.5, 643, True],
                        [100, 100, 249, 193, 1280, 720, 224, 196, True])
        for observation in observations:
            driver = MagicMock()
            driver.execute_script.return_value = observation
            with self.subTest(observation=observation):
                self.assertIsNone(keypad._wheel_adjustment(driver, WebElement(driver, "birthday-panel")))
            driver.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
