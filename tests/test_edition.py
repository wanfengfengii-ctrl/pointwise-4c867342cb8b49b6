import unittest

from tests.support import ApiError, Workday, scenario, section_topics


class EditionTests(unittest.TestCase):
    def test_release_keeps_section_order(self):
        with Workday() as day:
            day.add_article('lecture-1', 'talk', '天文', '周一看星')
            day.add_article('display-1', 'exhibit', '水彩', '大厅展出')
            day.add_article('lecture-2', 'talk', '阅读', '周末读书')
            selection = [
                {'topic': 'talk', 'articles': [{'article': 'lecture-2'}, {'article': 'lecture-1'}]},
                {'topic': 'exhibit', 'articles': [{'article': 'display-1'}]},
            ]
            expected = {
                'topics': ['talk', 'exhibit'],
                'sources': [['lecture-1', 1], ['lecture-2', 1], ['display-1', 1]],
                'body': '[讲座]\n天文\n周一看星\n\n阅读\n周末读书\n\n[展讯]\n水彩\n大厅展出',
            }
            proof = day.front('/proofs', {'selection': selection})
            released = day.front('/editions', {'edition': 'monday', 'selection': selection})
            day.front('/articles/revisions', {'article': 'lecture-1', 'title': '新的天文课', 'body': '周二看星'})
            frozen = day.front('/editions', edition='monday')
            replay = day.front('/editions', {'edition': 'monday', 'selection': selection})
            self.assertEqual(frozen, released)
            self.assertEqual(replay, released)
            self.assertEqual(proof['sections'], frozen['sections'])
            actual = {
                'topics': section_topics(frozen),
                'sources': [[article['article'], article['revision']] for section in frozen['sections'] for article in section['articles']],
                'body': frozen['body'],
            }
            self.assertEqual(actual, expected)
            with self.assertRaises(ApiError) as clash:
                day.front('/editions', {'edition': 'monday', 'selection': selection[::-1]})
            self.assertEqual((clash.exception.status, clash.exception.document['error']), (409, 'edition_conflict'))
            day.add_reader('A', 'talk', 'exhibit')
            sent = day.send('M-A', 'monday', 'A')
            self.assertEqual(sent['body'], expected['body'])
            self.assertEqual(sent['sections'], released['sections'])
            scenario('v1', {'selection': selection}, expected, actual, expected['body'], sent['body'],
                     ['app/edition/proofs.py', 'app/edition/releases.py', 'app/dispatch/compose.py'],
                     '按编辑明示栏序和三篇稿件的录入事件手排，冻结后仍使用第 1 版正文。')

    def test_empty_edition_refused(self):
        with Workday() as day:
            with self.assertRaises(ApiError) as empty:
                day.front('/editions', {'edition': 'open', 'selection': []})
            self.assertEqual((empty.exception.status, empty.exception.document['error']), (400, 'empty_edition'))
            with self.assertRaises(ApiError) as absent:
                day.front('/editions', edition='open')
            self.assertEqual((absent.exception.status, absent.exception.document['error']), (404, 'edition_not_found'))
            unknown = [{'topic': 'talk', 'articles': [{'article': 'one'}]}]
            with self.assertRaises(ApiError) as missing:
                day.front('/editions', {'edition': 'open', 'selection': unknown})
            self.assertEqual(missing.exception.document, {'error': 'article_revision_not_found'})
            day.reopen()
            with self.assertRaises(ApiError) as still_absent:
                day.front('/editions', edition='open')
            self.assertEqual(still_absent.exception.status, 404)
            day.add_article('one', 'talk', '报名说明', '东门入场')
            released = day.front('/editions', {'edition': 'open', 'selection': unknown})
            self.assertEqual(released['body'], '[讲座]\n报名说明\n东门入场')
            scenario('v2', {'edition': 'open', 'selection': []}, 'empty_edition', empty.exception.document['error'],
                     '[讲座]\n报名说明\n东门入场', released['body'], ['app/edition/releases.py', 'app/edition/catalog.py'],
                     '空刊和缺稿均不能占用刊号，补录的唯一稿件确定首个有效版本。')

    def test_proof_can_select_an_older_revision(self):
        with Workday() as day:
            day.add_article('ex', 'exhibit', '地点', '一楼')
            day.front('/articles/revisions', {'article': 'ex', 'title': '地点', 'body': '二楼'})
            selection = [{'topic': 'exhibit', 'articles': [{'article': 'ex', 'revision': 1}]}]
            released = day.front('/editions', {'edition': 'historic', 'selection': selection})
            self.assertEqual(released['sections'][0]['articles'][0]['revision'], 1)
            self.assertEqual(released['body'], '[展讯]\n地点\n一楼')
            self.assertEqual(day.front('/articles', article='ex')['body'], '二楼')
