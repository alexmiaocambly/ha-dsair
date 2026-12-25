"""水热交换器（设备类型 8/22）：用 DTA117D611 上抓到的真实报文验证完整查询、推送合并和自动变水温推断。"""

from pathlib import Path
import struct
import sys
import unittest
import select  # noqa: F401 — preload stdlib select to prevent clash with custom_components/ds_air/select.py


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components" / "ds_air"))

from ds_air_service.config import Config  # noqa: E402
from ds_air_service.ctrl_enum import EnumCmdType, EnumControl, EnumDevice  # noqa: E402
from ds_air_service.dao import HD  # noqa: E402
from ds_air_service.decoder import (  # noqa: E402
    HDInfoChangeResult,
    HDInfoQueryResult,
    decoder,
)
from ds_air_service.display import display  # noqa: E402
from ds_air_service.hd_curve import WaterCurveDetector, curve_water_temperature  # noqa: E402
from ds_air_service.param import HDNightEnergyParam, HDQueryInfoParam  # noqa: E402
from ds_air_service.service import Service  # noqa: E402

# 完整查询的回包（2026-12-25）：室外 7°C 水温 29.8°C；室外 -1°C 水温 37.6°C（线控器加了 3°C）
INFO_7 = "01060000010101020901c80064002602fa0021010122010023022a012402640025010126010127010028060032160008002902460000"
INFO_MINUS_1 = "01060000010101020901c80064002602fa00210101220100230278012402640025010126010127010028060032160008002902f6ff00"
# 推送：水温 34°C、除霜预热开始。不带室外温度和夜间节能
NOTIFY_34 = "060000210101220100230254012402640025010126010127010100"


def frame(cmd: int, body: str) -> bytes:
    # 网关主动推送的帧，设备类型是 0 而不是 8
    dev_type = 0 if cmd == 13 else 8
    payload = struct.pack("<BBBBIBIBH", 13, 0, 0, 0, 1, dev_type, 22, 0, cmd) + bytes.fromhex(body)
    return b"\x02" + struct.pack("<H", len(payload)) + payload + b"\x03"


def make_config() -> Config:
    config = Config()
    config.is_c611 = False
    config.is_d611 = True
    config.gateway_id = "gw"
    return config


def decode(cmd: int, body: str):
    return decoder(frame(cmd, body), make_config())[0]


class HDDecodeTests(unittest.TestCase):
    def test_full_query_reads_every_field(self):
        result = decode(12, INFO_7)
        self.assertIsInstance(result, HDInfoQueryResult)
        ((room, unit, status),) = result.records
        self.assertEqual((room, unit), (6, 0))
        self.assertEqual(status.switch, EnumControl.Switch.ON)
        self.assertEqual(status.mute, EnumControl.Switch.OFF)
        self.assertEqual((status.warm_temperature, status.cold_temperature), (29.8, 10.0))
        self.assertEqual((status.warm_upper, status.warm_lower), (55.0, 25.0))
        self.assertEqual((status.cold_upper, status.cold_lower), (20.0, 10.0))
        self.assertEqual((status.outdoor_temp, status.preheat, status.warm_cold), (7.0, 0, 1))
        self.assertEqual(status.night_energy_switch, EnumControl.Switch.OFF)
        self.assertEqual(status.night_energy_reduce_temp, 5.0)
        self.assertEqual((status.night_energy_start_hour, status.night_energy_end_hour), (22, 8))
        display(result)  # 调试日志会打印每个结果，不能抛异常

    def test_outdoor_temperature_can_be_negative(self):
        ((_, _, status),) = decode(12, INFO_MINUS_1).records
        self.assertEqual((status.outdoor_temp, status.warm_temperature), (-1.0, 37.6))

    def test_notify_leaves_missing_fields_empty(self):
        result = decode(13, NOTIFY_34)
        self.assertIsInstance(result, HDInfoChangeResult)
        self.assertEqual((result.status.warm_temperature, result.status.preheat), (34.0, 1))
        self.assertIsNone(result.status.outdoor_temp)
        self.assertIsNone(result.status.night_energy_switch)

    def test_unknown_and_odd_length_tags_are_skipped(self):
        status = decode(13, "060000" "630301020329010523022a0100").status
        self.assertEqual(status.warm_temperature, 29.8)
        self.assertIsNone(status.outdoor_temp)

    def test_truncated_frames_do_not_raise(self):
        self.assertEqual(decode(12, INFO_7[:60]).records, [])
        self.assertIsNone(decode(13, NOTIFY_34[:20]).status)


class HDQueryParamTests(unittest.TestCase):
    def test_query_matches_the_official_app(self):
        param = HDQueryInfoParam()
        data = param.to_string(make_config())
        self.assertEqual((param.target, param.cmd_type), (EnumDevice.HD, EnumCmdType.NEW_HD_DEVICE_INFO))
        self.assertEqual(data[5], 0)  # subbody_ver
        self.assertEqual(data[19:-1].hex(), "ff000000")


class HDServiceCase(unittest.TestCase):
    def setUp(self):
        self.service = Service()
        self.service._config = make_config()
        self.hd = HD(self.service._config)
        self.hd.room_id, self.hd.unit_id = 6, 0
        self.service._hds = [self.hd]
        self.service._ready = True
        self.sent = []
        self.service.send_msg = self.sent.append
        self.updates = []
        self.service.register_hd_hook(self.hd, lambda **kw: self.updates.append(kw["status"]))


class HDServiceTests(HDServiceCase):
    def test_notify_keeps_known_values_and_asks_for_the_full_state(self):
        decode(12, INFO_7).do(self.service)
        self.assertEqual(self.sent, [])  # 查询结果不能再引出查询，否则会死循环
        decode(13, NOTIFY_34).do(self.service)
        self.assertEqual(self.hd.status.warm_temperature, 34.0)
        self.assertEqual(self.hd.status.outdoor_temp, 7.0)
        self.assertEqual(self.hd.status.night_energy_reduce_temp, 5.0)
        self.assertEqual([type(p) for p in self.sent], [HDQueryInfoParam])
        self.assertEqual(len(self.updates), 2)

    def test_info_before_entities_exist_is_kept(self):
        self.service._hd_hook = []
        self.service._ready = False
        decode(12, INFO_7).do(self.service)
        self.assertEqual(self.hd.status.outdoor_temp, 7.0)

    def test_other_rooms_are_ignored(self):
        decode(13, "05" + NOTIFY_34[2:]).do(self.service)
        self.assertIsNone(self.hd.status.warm_temperature)
        self.assertEqual(self.sent, [])


class HDNightEnergyTests(HDServiceCase):
    """夜间节能：一条指令带全部 6 个字节，格式照官方 App。"""

    def test_change_one_field_sends_all_of_them(self):
        decode(12, INFO_7).do(self.service)
        self.service.hd_night_energy(self.hd, night_energy_switch=EnumControl.Switch.ON)
        self.service.hd_night_energy(self.hd, night_energy_reduce_temp=3, night_energy_start_minute=30)
        self.assertEqual([type(p) for p in self.sent], [HDNightEnergyParam] * 2)
        first, second = (p.to_string(make_config()) for p in self.sent)
        self.assertEqual((first[5], first[17]), (0, 15))  # subbody_ver、指令号
        self.assertEqual(first[19:-1].hex(), "060000" "2706" "013216000800")
        self.assertEqual(second[19:-1].hex(), "060000" "2706" "011e161e0800")
        self.assertEqual(self.hd.status.night_energy_switch, EnumControl.Switch.ON)
        self.assertEqual(self.hd.status.warm_temperature, 29.8)

    def test_refused_until_the_current_setting_is_known(self):
        with self.assertRaises(ValueError):
            self.service.hd_night_energy(self.hd, night_energy_reduce_temp=3)
        self.assertEqual(self.sent, [])

    def test_refused_while_cooling_with_the_mode_on(self):
        decode(12, INFO_7).do(self.service)
        self.hd.status.warm_cold = 2
        self.hd.status.night_energy_switch = EnumControl.Switch.ON
        with self.assertRaises(ValueError):
            self.service.hd_night_energy(self.hd, night_energy_reduce_temp=3)
        self.assertEqual(self.sent, [])

    def test_reply_updates_the_setting_and_not_the_preheat_flag(self):
        decode(12, INFO_7).do(self.service)
        decode(15, "060000" "2706" "011e171e0700" "00").do(self.service)
        status = self.hd.status
        self.assertEqual((status.night_energy_switch, status.night_energy_reduce_temp), (EnumControl.Switch.ON, 3.0))
        self.assertEqual((status.night_energy_start_hour, status.night_energy_start_minute), (23, 30))
        self.assertEqual((status.night_energy_end_hour, status.preheat), (7, 0))


class WaterCurveTests(unittest.TestCase):
    def feed(self, *samples):
        detector = WaterCurveDetector()
        for now, outdoor, water in samples:
            detector.feed(outdoor, water, now)
        return detector.following

    def test_default_curve(self):
        for outdoor, water in ((-20, 40), (-10, 40), (-1, 34.6), (0, 34), (7, 29.8), (15, 25), (30, 25)):
            self.assertAlmostEqual(curve_water_temperature(outdoor), water)

    def test_water_following_outdoor_is_detected(self):
        # 10:15~10:19 实测，中间几次是室外先变、水温还没跟上
        self.assertIs(self.feed((0, 7, 29.8), (76, 0, 29.8), (113, 0, 34), (121, 6, 34), (172, 6, 30.4)), True)

    def test_shifted_curve_is_detected(self):
        self.assertIs(self.feed((0, 7, 32.8), (60, -1, 37.6)), True)

    def test_one_reading_is_not_enough(self):
        self.assertIsNone(self.feed((0, 7, 29.8), (300, 7, 29.8)))

    def test_changing_the_shift_is_not_enough(self):
        self.assertIsNone(self.feed((0, 7, 34.8), (17, 7, 29.8), (19, 7, 33.8)))

    def test_fixed_temperature_clears_the_hint(self):
        # 10:36 在线控器上调成 38°C，之后室外 -1 → 5 → 6 → 7 水温都不变
        samples = [(0, 7, 32.8), (60, -1, 37.6), (700, -1, 38), (715, 5, 38), (760, 6, 38)]
        self.assertIs(self.feed(*samples), True)
        self.assertIs(self.feed(*samples, (805, 7, 38)), False)

    def test_lag_behind_outdoor_does_not_clear_the_hint(self):
        self.assertIs(self.feed((0, 7, 29.8), (30, 6, 30.4), (60, 0, 30.4), (95, 0, 34), (100, 6, 34), (140, 6, 30.4)), True)

    def test_whole_degree_schedule_on_the_curve_is_not_auto(self):
        # 定时调温 35°C / 38°C，室外正好 5°C / 0°C 时差值都是 4
        self.assertIsNot(self.feed((0, 5, 35), (36000, 0, 38)), True)


if __name__ == "__main__":
    unittest.main()
