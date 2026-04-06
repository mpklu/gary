"""Tests for hardware detection utilities."""

from __future__ import annotations

from unittest.mock import patch, MagicMock

from gary.hardware import detect_ram_gb, recommend_model, detect_hardware_info


class TestDetectRamGb:
    def test_detects_32gb(self):
        result = MagicMock()
        result.stdout = "34359738368\n"  # 32 GB in bytes
        result.returncode = 0
        with patch("subprocess.run", return_value=result):
            assert detect_ram_gb() == 32

    def test_detects_16gb(self):
        result = MagicMock()
        result.stdout = "17179869184\n"
        result.returncode = 0
        with patch("subprocess.run", return_value=result):
            assert detect_ram_gb() == 16

    def test_detects_8gb(self):
        result = MagicMock()
        result.stdout = "8589934592\n"
        result.returncode = 0
        with patch("subprocess.run", return_value=result):
            assert detect_ram_gb() == 8

    def test_returns_none_on_failure(self):
        with patch("subprocess.run", side_effect=OSError("not macOS")):
            assert detect_ram_gb() is None


class TestRecommendModel:
    def test_8gb_gets_llama3(self):
        assert recommend_model(8) == ("llama3", "Llama 3 8B")

    def test_16gb_gets_gemma4_e2b(self):
        assert recommend_model(16) == ("gemma4:e2b", "Gemma 4 E2B")

    def test_24gb_gets_gemma4_e4b(self):
        assert recommend_model(24) == ("gemma4:e4b", "Gemma 4 E4B")

    def test_32gb_gets_gemma4_e4b(self):
        assert recommend_model(32) == ("gemma4:e4b", "Gemma 4 E4B")

    def test_48gb_gets_gemma4_26b(self):
        assert recommend_model(48) == ("gemma4:26b", "Gemma 4 26B MoE")

    def test_64gb_gets_gemma4_26b(self):
        assert recommend_model(64) == ("gemma4:26b", "Gemma 4 26B MoE")

    def test_none_ram_gets_llama3(self):
        assert recommend_model(None) == ("llama3", "Llama 3 8B")

    def test_4gb_gets_llama3(self):
        assert recommend_model(4) == ("llama3", "Llama 3 8B")


class TestDetectHardwareInfo:
    def test_returns_dict_with_expected_keys(self):
        """Test that detect_hardware_info returns dict with correct keys."""
        machine_result = MagicMock()
        machine_result.stdout = "MacBookPro18,3\n"
        machine_result.returncode = 0

        chip_result = MagicMock()
        chip_result.stdout = "Apple M2 Max\n"
        chip_result.returncode = 0

        def mock_run(cmd, **kwargs):
            if "hw.model" in cmd:
                return machine_result
            elif "machdep.cpu.brand_string" in cmd:
                return chip_result
            return None

        with patch("subprocess.run", side_effect=mock_run):
            with patch("gary.hardware.detect_ram_gb", return_value=16):
                info = detect_hardware_info()
                assert isinstance(info, dict)
                assert "machine" in info
                assert "chip" in info
                assert "ram_gb" in info
                assert info["machine"] == "MacBookPro18,3"
                assert info["chip"] == "Apple M2 Max"
                assert info["ram_gb"] == 16

    def test_returns_defaults_on_failure(self):
        """Test that detect_hardware_info returns defaults when sysctl fails."""
        with patch("subprocess.run", side_effect=OSError("sysctl not found")):
            with patch("gary.hardware.detect_ram_gb", return_value=None):
                info = detect_hardware_info()
                assert info["machine"] == "unknown"
                assert info["chip"] == "unknown"
                assert info["ram_gb"] is None
