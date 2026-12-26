import unittest
from benchmark_memory import summarize
from capture_memory import metrics


def sample(t, footprint, metal=20, compressed=30):
    return f"{t} memory: {footprint} MB in use, graphics {metal} MB, by label 0:10, by the system's count graphics 2 media 0 network 0 own 5 compressed {compressed}\n"


class BenchmarkTests(unittest.TestCase):
    def test_phase_and_distinct_madeira_peak(self):
        log = sample("01:00.000", 100) + sample("01:10.000", 200) + sample("01:20.000", 150)
        result = summarize(log, "[footprint] rev=x phys=250 MB (peak 250)", "01:10.000", "01:20.000")
        self.assertEqual(result["probe_samples"], 2)
        self.assertEqual(result["median_footprint_mib"], 175)
        self.assertEqual(result["sampled_peak_footprint_mib"], 200)
        self.assertEqual(result["madeira_whole_log_sampled_peak_mib"], 250)

    def test_hour_rollover(self):
        log = sample("59:50.000", 100) + "00:00.000 busy:foo\n" + sample("00:10.000", 200)
        result = summarize(log, start="59:50.000", end="00:10.000")
        self.assertEqual(result["sample_span_seconds"], 20)
        self.assertEqual(result["sampled_peak_footprint_mib"], 200)

    def test_missing_data_is_not_zero(self):
        with self.assertRaises(ValueError):
            summarize("failed startup")
        with self.assertRaises(ValueError):
            summarize(sample("00:10.000", 100), start="01:00.000")

    def test_device_counter_units_and_reset(self):
        rows = [dict(elapsed_s=1, physFootprint=2**20, memCompressed=0, diskBytesWritten=100),
                dict(elapsed_s=3, physFootprint=2**21, memCompressed=2**20, diskBytesWritten=500)]
        result = metrics(rows)
        self.assertEqual(result["sampled_peak_footprint_mib"], 2)
        self.assertEqual(result["disk_write_bytes_per_s"], 200)
        rows[-1]["diskBytesWritten"] = 0
        self.assertIsNone(metrics(rows)["disk_write_delta_bytes"])

    def test_paging_and_read_counters(self):
        rows = [dict(elapsed_s=0, physFootprint=1, memCompressed=0, diskBytesWritten=0, diskBytesRead=100, vmPageIns=10, faults=20),
                dict(elapsed_s=2, physFootprint=1, memCompressed=0, diskBytesWritten=0, diskBytesRead=400, vmPageIns=15, faults=50)]
        result = metrics(rows)
        self.assertEqual(result['disk_read_delta_bytes'], 300)
        self.assertEqual(result['page_ins_delta'], 5)
        self.assertEqual(result['faults_delta'], 30)
        rows[-1]['vmPageIns'] = 1
        self.assertIsNone(metrics(rows)['page_ins_delta'])


if __name__ == "__main__":
    unittest.main()
