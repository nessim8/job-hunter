"""Offline tests: no network. Run with  python -m unittest discover tests"""
import unittest
from datetime import datetime, timedelta, timezone

from hunter import match
from hunter.model import make_job
from hunter.run import dedupe
from hunter.sources.feeds import parse_rss
from hunter.sources.workday import parts, posted_on

P = match.load_profile()
NOW = datetime.now(timezone.utc)


def job(title, desc="", location="", remote=None, days=3, company="Acme", source="X", etype=""):
    return make_job(source=source, title=title, company=company, url="https://x/1", location=location,
                    remote=remote, posted_at=(NOW - timedelta(days=days)).isoformat(),
                    description=desc, employment_type=etype)


UPSTREAM = ("We're looking for a founding growth operator. Ship growth experiments every week, "
            "find the first repeatable acquisition channel, write the copy, build landing pages. "
            "AI-native: agents and automation. You've lived pre-product-market-fit at a startup. "
            "Seed stage, YC, Paris office at Station F. Open to freelance or fractional short-term. "
            "1+ years experience. Partnerships, content, outbound, launch, positioning, messaging.")


class Identify(unittest.TestCase):
    def test_lane(self):
        self.assertEqual(match.identify(job("Founding Growth Marketer"), P), 3)
        self.assertEqual(match.identify(job("Head of Growth"), P), 3)
        self.assertEqual(match.identify(job("Partnerships Manager EMEA"), P), 2)
        self.assertEqual(match.identify(job("Marketing Manager"), P), 1)

    def test_deal_breakers(self):
        for t in ("SDR France", "Account Executive", "Growth Engineer", "Marketing Intern",
                  "VP Marketing", "Senior Software Engineer", "Director of Growth"):
            self.assertIsNone(match.identify(job(t), P), t)

    def test_fractional_cmo_kept(self):
        self.assertEqual(match.identify(job("Fractional CMO"), P), 3)


class Gates(unittest.TestCase):
    def test_years(self):
        g = match.gate(job("Head of Growth", "You have 8+ years of experience in B2B"), P)
        self.assertIn("Years", [x[0] for x in g if x[1] == "FAIL"])
        g = match.gate(job("Head of Growth", "3-5 years of experience"), P)
        self.assertFalse([x for x in g if x[1] == "FAIL"])

    def test_language(self):
        g = match.gate(job("Growth Manager", "Fluent German is required for this role."), P)
        self.assertIn("Language", [x[0] for x in g if x[1] == "FAIL"])
        g = match.gate(job("Growth Manager", "French is a must, Spanish is a plus."), P)
        self.assertFalse([x for x in g if x[1] == "FAIL"])

    def test_german_posting(self):
        d = ("Wir suchen eine Marketing Manager und du bist bei uns für die Kampagnen mit dem Team "
             "zuständig. Unsere Firma ist nicht groß, aber wir sind mit Leidenschaft dabei und die "
             "Arbeit ist für eine neue Rolle und der Markt ist bei uns zu sehen. ") * 3
        g = match.gate(job("Marketing Manager", d), P)
        self.assertIn("Language", [x[0] for x in g if x[1] == "FAIL"])

    def test_old(self):
        g = match.gate(job("Head of Growth", days=75), P)
        self.assertIn("Fresh", [x[0] for x in g if x[1] == "FAIL"])

    def test_us_roles_dropped(self):
        g = match.gate(job("Head of Growth", "Remote, US only."), P)
        self.assertTrue([x for x in g if x[1] == "FAIL"])
        g = match.gate(job("Head of Marketing", "Build our brand.", location="San Francisco Bay Area", remote=True), P)
        self.assertIn("Work rule", [x[0] for x in g if x[1] == "FAIL"])

    def test_remote_europe_from_description(self):
        j = job("Growth Lead", "This role is fully remote within Europe (CET +/- 2).", location="Remote", remote=True)
        self.assertEqual(match.region(j)[0], "europe")
        j = job("Growth Lead", "You can work from anywhere in the world.", location="Remote", remote=True)
        self.assertEqual(match.region(j)[0], "world")
        j = job("Growth Lead", "We are a remote team.", location="Remote", remote=True)
        self.assertEqual(match.region(j)[0], "unknown")

    def test_sales_leader_dropped(self):
        d = ("We're hiring a Sales Leader. Lead and coach the sales team, own the quota and OTE, "
             "close new deals with account executives.")
        g = match.gate(job("GTM Lead, France", d, location="Paris"), P)
        self.assertIn("Role type", [x[0] for x in g if x[1] == "FAIL"])

    def test_uk_right_to_work_fails(self):
        g = match.gate(job("Growth Lead", "You must have the right to work in the UK."), P)
        self.assertTrue([x for x in g if x[1] == "FAIL"])


class Score(unittest.TestCase):
    def test_upstream_like_role_scores_high(self):
        j = job("Founding Growth", UPSTREAM, location="Paris, France")
        r = match.score(j, P, match.identify(j, P))
        self.assertGreaterEqual(r["score"], 8, r["rubric"])
        self.assertEqual(r["where"], "France")
        self.assertTrue(r["contract_friendly"])

    def test_priority_order(self):
        fr = match.location_priority(job("x", location="Lyon"), P)[0]
        it = match.location_priority(job("x", location="Rome, Italy"), P)[0]
        em = match.location_priority(job("x", location="Remote - EMEA", remote=True), P)[0]
        ww = match.location_priority(job("x", location="Anywhere in the World", remote=True), P)[0]
        ber = match.location_priority(job("x", location="Berlin"), P)[0]
        us = match.location_priority(job("x", location="New York", remote=True), P)[0]
        self.assertTrue(fr > em == it > ww >= ber > us)

    def test_failed_gate_zeroes_score(self):
        j = job("Head of Growth", UPSTREAM + " 10+ years of experience required.", location="Paris")
        r = match.score(j, P, 3)
        self.assertEqual(r["score"], 0)


class Plumbing(unittest.TestCase):
    def test_dedupe_prefers_company_ats(self):
        a = job("Head of Growth", company="Acme Inc", source="Remotive")
        b = job("Head of Growth", company="ACME", source="ATS/ashby")
        out = dedupe([a, b])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["source"], "ATS/ashby")
        self.assertEqual(out[0]["sources"], ["ATS/ashby", "Remotive"])

    def test_rss_wwr(self):
        rss = """<?xml version="1.0"?><rss><channel><item><title>Acme: Growth Marketing Manager</title>
        <region>Anywhere in the World</region><link>https://weworkremotely.com/x</link>
        <pubDate>Mon, 14 Dec 2026 10:00:00 +0000</pubDate><description>&lt;p&gt;Build growth &amp; partnerships&lt;/p&gt;</description>
        </item></channel></rss>"""
        out = parse_rss(rss, "We Work Remotely", split_company=True)
        self.assertEqual(out[0]["company"], "Acme")
        self.assertEqual(out[0]["title"], "Growth Marketing Manager")
        self.assertTrue(out[0]["posted_at"].startswith("2026-12-14"))

    def test_workday(self):
        self.assertEqual(parts("https://salesforce.wd12.myworkdayjobs.com/en-US/External_Career_Site"),
                         ("salesforce.wd12.myworkdayjobs.com", "salesforce", "External_Career_Site"))
        self.assertTrue(posted_on("Posted 3 Days Ago"))
        self.assertEqual(posted_on(""), "")


if __name__ == "__main__":
    unittest.main()
