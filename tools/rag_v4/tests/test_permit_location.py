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


    def test_taichung_services(self):
        for query, suffix in (
            ("臺中市台胞證去哪裡辦？", ""),
            ("台中附近哪裡可以辦台胞證", ""),
            ("台中台胞證過期去哪裡辦", "renewal/expired/"),
            ("台中台胞證可以自己辦嗎", ""),
            ("請問台中哪裡辦台胞證比較快", "urgent/"),
            ("台中假日哪裡可以辦台胞證", ""),
            ("台中哪裡辦台胞證不用留護照", ""),
            ("台中哪裡辦台胞證可以順便拍照", "photo-service/"),
        ):
            with self.subTest(query=query):
                self.assertEqual(runtime.taichung_service_source(query),
                                 "https://yesvisa.org/taichung-taiwan-compatriot-permit/" + suffix)

    def test_taichung_service_boundaries(self):
        for query in ("附近哪裡可以辦台胞證", "桃園台胞證去哪裡辦", "台中台胞證去哪裡辦桃園取件",
                      "台中12/26假日哪裡可以辦台胞證", "台中國定假日哪裡可以辦台胞證",
                      "台中週五24小時台胞證急件哪裡辦", "台中台胞證照片規格",
                      "台中台灣大道台胞證停車入口", "台中台胞證急件哪裡辦今天能取嗎"):
            with self.subTest(query=query):
                self.assertIsNone(runtime.taichung_service_source(query))
