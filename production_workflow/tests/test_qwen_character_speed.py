import unittest
from unittest.mock import patch
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pfw

class TestCharacterSpeed(unittest.TestCase):
    def check(self, name, args=(), fast=False, images=("in.png",), steps=None):
        with patch.object(sys, "argv", ["pfw.py","edit","--images",*images,"--prompt","abc","--out",name,*args]), patch.object(pfw,"submit_edit",return_value={"prompt_id":"offline"}) as submit, patch("builtins.print"):
            pfw.main()
            kw=submit.call_args.kwargs
            self.assertEqual(kw["steps"], steps or (4 if fast else 20))
            self.assertEqual(kw["cfg"],1.0 if fast else 4.0)
            self.assertEqual(kw["extra_loras"],[(pfw.QWEN_LIGHTNING_4STEP,1.0)] if fast else None)

    def test_speed(self):
        for n in ("face","fullbody"):
            self.check("character_lock/name/"+n+".png",fast=True)
        self.check("elsewhere.png",["--lightning"],True)

    def test_fallback(self):
        f="character_lock/name/face.png"
        self.check(f,["--no-lightning"])
        self.check(f,["--steps","18"],steps=18)
        self.check(f,["--lora","custom"])
        self.check(f,images=("in.png","other.png"))
        self.check("character_lock/name/scene.png")
        self.check("face.png")

    def test_invalid(self):
        with self.assertRaises(ValueError):
            self.check("f.png",["--lightning","--steps","20"])
