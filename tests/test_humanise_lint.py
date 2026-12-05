import unittest
from humanise_lint import lint_text, extract_html_content


class TestHumaniseLint(unittest.TestCase):
    def test_banned_phrase_hit(self):
        text = "I am writing to apply for the role. I will leverage my skills."
        issues = lint_text(text, [text], [], [], kind="cover")
        errors = [i for i in issues if i.level == "ERROR"]
        rules = {i.rule for i in errors}
        self.assertIn("banned-word", rules)
        self.assertTrue(len(errors) >= 2)

    def test_em_dash_hit(self):
        html_doc = "<html><body><p>I built the tool &mdash; it worked well.</p></body></html>"
        plain, paras, lis, entities = extract_html_content(html_doc)
        issues = lint_text(plain, paras, lis, entities, kind="cover", raw_html=html_doc)
        dash_errors = [i for i in issues if i.level == "ERROR" and i.rule == "dashes"]
        self.assertTrue(len(dash_errors) >= 1)

    def test_date_range_not_hit(self):
        text = "BEng Software Engineering, 2016 – 2020. Worked Jan 2024 – Mar 2025 on a 4.5-year project."
        issues = lint_text(text, [text], [], [], kind="cv")
        dash_errors = [i for i in issues if i.level == "ERROR" and i.rule == "dashes"]
        self.assertEqual(dash_errors, [])

    def test_long_sentence_warn(self):
        long_sent = " ".join(["word"] * 38) + "."
        issues = lint_text(long_sent, [long_sent], [], [], kind="message")
        warns = [i for i in issues if i.level == "WARN" and i.rule == "long-sentence"]
        self.assertEqual(len(warns), 1)

    def test_metric_dense_paragraph_warn(self):
        para = "Cut latency by 40%, raised throughput by 25%, saved 12 hours, and served 500 users."
        issues = lint_text(para, [para], [], [], kind="message")
        warns = [i for i in issues if i.level == "WARN" and i.rule == "metric-dense"]
        self.assertEqual(len(warns), 1)

    def test_clean_sample_passes(self):
        text = (
            "Your team needs someone who can turn messy client requirements into working SQL and API specs without slowing down delivery.\n\n"
            "At Quantexa, I wrote data mappings for 12 bank feeds. It worked. "
            "I also built a small Python check that caught schema drift before release.\n\n"
            "I hold a Graduate visa with full right to work until 4 February 2027."
        )
        paras = [p.strip() for p in text.split("\n\n")]
        issues = lint_text(text, paras, [], [], kind="cover")
        self.assertEqual(issues, [])


if __name__ == "__main__":
    unittest.main()
