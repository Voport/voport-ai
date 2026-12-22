import os
import sys
import unittest
from unittest import mock

import sounds


class TestSounds(unittest.TestCase):
    def setUp(self):
        self._old = {k: os.environ.get(k) for k in sounds._ENABLED_ENV}

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_enabled_default(self):
        for k in sounds._ENABLED_ENV:
            os.environ.pop(k, None)
        self.assertTrue(sounds.sound_enabled())

    def test_disabled_by_env(self):
        os.environ["VOPORT_SOUND"] = "0"
        self.assertFalse(sounds.sound_enabled())
        os.environ["VOPORT_SOUND"] = "off"
        self.assertFalse(sounds.sound_enabled())
        os.environ["VOPORT_SOUND"] = "1"
        self.assertTrue(sounds.sound_enabled())

    def test_play_disabled_returns_false(self):
        os.environ["VOPORT_SOUND"] = "0"
        with mock.patch.object(sounds, "_play") as p:
            self.assertFalse(sounds.play("sent", async_=False))
            p.assert_not_called()

    def test_play_never_raises(self):
        os.environ["VOPORT_SOUND"] = "1"
        with mock.patch.object(sounds, "_play", side_effect=RuntimeError("boom")):
            self.assertFalse(sounds.play("reply", async_=False))

    def test_play_async_dispatches_thread(self):
        import threading
        os.environ["VOPORT_SOUND"] = "1"
        called = threading.Event()
        with mock.patch.object(sounds, "_play", side_effect=lambda _k: (called.set(), True)[1]) as p:
            self.assertTrue(sounds.play("sent", async_=True))
            self.assertTrue(called.wait(timeout=2.0))
            p.assert_called_once_with("sent")


if __name__ == "__main__":
    unittest.main()
