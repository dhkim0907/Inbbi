import unittest

from server.inbbi_server.login_evidence import collect_identity_pair, collect_learning_profile, confirm_login, summarize_pair
from server.inbbi_server.iclass_login import LoginStatus


def snapshot(value="123", **changes):
    return {"trusted_origin": True, "login_form": False, "logout_link": True,
            "identities": [{"source": "notification_userid", "value": value}], **changes}


class EvidenceTest(unittest.TestCase):
    def test_stable_candidate_is_not_production_auth(self):
        report = summarize_pair(snapshot(), snapshot())
        self.assertTrue(report["candidate_check_passed"])
        self.assertFalse(report["automatic_authentication_verified"])
        self.assertNotIn("123", str(report))

    def test_identity_change_is_rejected(self):
        self.assertFalse(summarize_pair(snapshot(), snapshot("456"))["candidate_check_passed"])

    def test_missing_or_invalid_identity_is_rejected(self):
        for value in (None, "", "0", "guest", "123x"):
            with self.subTest(value=value):
                self.assertFalse(summarize_pair(snapshot(value), snapshot(value))["candidate_check_passed"])

    def test_login_form_logout_and_origin_must_agree(self):
        for change in ({"trusted_origin": False}, {"login_form": True}, {"logout_link": False}):
            with self.subTest(change=change):
                self.assertFalse(summarize_pair(snapshot(), snapshot(**change))["candidate_check_passed"])

    def test_conflicting_sources_are_rejected(self):
        conflicting = snapshot()
        conflicting["identities"].append({"source": "user_menu_profile", "value": "456"})
        self.assertFalse(summarize_pair(conflicting, conflicting)["candidate_check_passed"])

    def test_unrecognized_source_cannot_identify_user(self):
        page = snapshot(identities=[{"source": "course_student", "value": "123"}])
        self.assertFalse(summarize_pair(page, page)["candidate_check_passed"])


class CollectTest(unittest.IsolatedAsyncioTestCase):
    async def test_profile_only_accepts_fields_from_selected_own_profile(self):
        class ProfileTab:
            closed = False

            def __init__(self, redirected):
                self.redirected = redirected

            async def goto(self, url, **kwargs):
                self.url = url.replace("id=123", "id=456") if self.redirected else url

            async def evaluate(self, expression):
                if self.redirected:
                    raise AssertionError("must not read a different account")
                return {"department": ["컴퓨터공학과"], "affiliation": ["공과대학"], "grade": ["3 학년"]}

            async def close(self):
                self.closed = True

        class Dashboard:
            url = "https://learn.inha.ac.kr/"

            def __init__(self, tab):
                self.tab = tab
                self.context = self

            async def new_page(self):
                return self.tab

            async def evaluate(self, expression):
                return {"names": ["김도현"], "profileIds": ["123"]}

        for redirected in (False, True):
            with self.subTest(redirected=redirected):
                tab = ProfileTab(redirected)
                profile = await collect_learning_profile(Dashboard(tab))
                self.assertEqual(profile.display_name, "김도현")
                self.assertEqual(profile.department, None if redirected else "컴퓨터공학과")
                self.assertEqual(profile.grade, None if redirected else 3)
                self.assertTrue(tab.closed)

    async def test_login_confirmed_without_claiming_app_identity(self):
        class Page:
            url = "https://learn.inha.ac.kr/"
            reloaded = False

            async def evaluate(self, expression):
                return snapshot(identities=[])

            async def reload(self, **kwargs):
                self.reloaded = True

        page = Page()
        result = await confirm_login(page, wait_seconds=0)
        self.assertEqual(result.status, LoginStatus.LOGIN_CONFIRMED)
        self.assertIsNone(result.user_id)
        self.assertTrue(page.reloaded)

    async def test_login_reappearing_after_reload_is_not_confirmed(self):
        class Page:
            url = "https://learn.inha.ac.kr/"
            reloaded = False

            async def evaluate(self, expression):
                return snapshot(login_form=self.reloaded)

            async def reload(self, **kwargs):
                self.reloaded = True

        result = await confirm_login(Page(), wait_seconds=0)
        self.assertEqual(result.status, LoginStatus.INDETERMINATE)

    async def test_login_confirmation_does_not_accept_wrong_origin(self):
        class Page:
            url = "https://other.example/"

            async def evaluate(self, expression):
                raise AssertionError("must not inspect")

        result = await confirm_login(Page(), wait_seconds=0)
        self.assertEqual(result.status, LoginStatus.INDETERMINATE)

    async def test_wrong_origin_does_not_read_or_reload(self):
        class WrongOrigin:
            url = "https://other.example/"

            async def evaluate(self, expression):
                raise AssertionError("Must not read")

            async def reload(self, **kwargs):
                raise AssertionError("Must not reload")

        result = await collect_identity_pair(WrongOrigin())
        self.assertFalse(result["candidate_check_passed"])

    async def test_reload_identity_change_rejected(self):
        class Page:
            url = "https://learn.inha.ac.kr/"
            reloaded = False

            async def evaluate(self, expression):
                return snapshot("456" if self.reloaded else "123")

            async def reload(self, **kwargs):
                self.reloaded = True

        page = Page()
        result = await collect_identity_pair(page)
        self.assertTrue(page.reloaded)
        self.assertFalse(result["candidate_check_passed"])
