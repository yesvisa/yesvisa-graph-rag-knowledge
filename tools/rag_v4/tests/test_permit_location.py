"""Regression coverage for explicit permit location intent. No network/model needed."""
import importlib.util
from pathlib import Path
import unittest

RUNTIME = Path(__file__).resolve().parents[3] / "deployments/rag_v4/retrieval_runtime/search.py"
spec = importlib.util.spec_from_file_location("permit_search", RUNTIME)
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


class PermitLocationTests(unittest.TestCase):
    def test_explicit_city(self):
        for city, slug in (("臺北", "taipei"), ("新北", "newtaipei"), ("桃園", "taoyuan"), ("台中", "taichung")):
            with self.subTest(city=city):
                self.assertEqual(runtime.permit_location_source(city+"台胞證哪裡辦？"),
                                 f"https://yesvisa.org/{slug}-taiwan-compatriot-permit/")

    def test_store(self):
        for query, slug in (
            ("板橋新埔台胞證門市在哪裡，怎麼辦理", "xinpu"),
            ("板南線下班七點後才到，台胞證過期，哪裡可面交？", "xinpu"),
            ("台中週日帶孩子和長輩辦台胞證，沒有照片，哪裡好停車又能少跑一趟？", "wenxin-chongde-store"),
            ("台中公益路辦台胞證，停車入口在哪？", "taichung"),
            ("住南崁只有週日能面交台胞證，哪裡能拍照又能寄回？", "taoyuan"),
        ):
            with self.subTest(query=query):
                self.assertEqual(runtime.permit_location_source(query), f"https://yesvisa.org/chain-store/{slug}/")

    def test_no_location_override(self):
        for query in ("台胞證哪裡辦", "附近台胞證哪裡辦", "新竹新埔台胞證門市", "板橋新埔門市在哪裡辦護照",
                      "新北台胞證哪裡辦，台中取件", "桃園台胞證哪裡辦急件", "新埔台胞證門市開幕了嗎",
                      "新埔門市可以自己辦台胞證嗎", "台中台胞證台灣大道和文心崇德停車比較",
                      "中壢辦台胞證，週日出發，能到店嗎", "板南線台北台胞證門市", "文心崇德台胞證門市照片規格"):
            with self.subTest(query=query):
                self.assertIsNone(runtime.permit_location_source(query))
