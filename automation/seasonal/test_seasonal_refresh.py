import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from PIL import Image
import seasonal_refresh as refresh


def row(mid, opened, members):
    return {'mal_id':mid, 'aired':{'from':opened}, 'members':members}


class FakeProvider:
    def __init__(self, rows):
        self.rows = rows
    def tenrai(self, path, **params):
        assert params['sfw'] == 'true'
        return {'data':self.rows, 'pagination':{'has_next_page':False}}
    def art(self):
        return object()


class RefreshTests(unittest.TestCase):
    def test_quarter_rollover(self):
        self.assertEqual(refresh.seasons(date(2026,12,2)), ((2026,'fall'),(2027,'winter')))
        self.assertEqual(refresh.seasons(date(2027,1,10)), ((2027,'winter'),(2027,'spring')))

    def test_rank_and_scope(self):
        provider = FakeProvider([row(1,'2027-01-30',20),row(2,'2027-03-02',100),row(2,'2027-03-02',100),row(3,'2026-12-31',400),row(4,None,500),row(5,'2027-04-01',600)])
        result = refresh.season_rows(provider,2027,'winter')
        self.assertEqual([r['mal_id'] for r in result],[2,1])

    def test_sparse_preserves_live(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(refresh,'anime_card',return_value=None):
            out = Path(tmp)
            report = refresh.build_target(FakeProvider([row(1,'2027-01-10',20)]),out,'upcoming',2027,'winter')
            self.assertEqual(report['status'],'retained')
            self.assertFalse((out/refresh.DESTINATION/'upcoming.webp').exists())

    def test_stage_only_validated_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            drafts, repo = base/'drafts', base/'repo'
            dest = 'v3/anime-discover/backdrops/this-season.webp'
            other = 'v3/anime-discover/backdrops/upcoming.webp'
            for root in (drafts, repo):
                (root/dest).parent.mkdir(parents=True)
            Image.new('RGB',(3840,2160),'blue').save(drafts/dest, 'WEBP')
            (repo/dest).write_bytes(b'old current')
            (repo/other).write_bytes(b'old upcoming')
            digest = hashlib.sha256((drafts/dest).read_bytes()).hexdigest()
            manifest = {'review_required':True,'targets':[{'slug':'this-season','status':'draft','verified_cards':12,'file':dest,'sha256':digest},{'slug':'upcoming','status':'retained'}]}
            (drafts/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
            subprocess.run([sys.executable,str(refresh.ROOT/'stage_drafts.py'),str(drafts),str(repo)],check=True)
            self.assertEqual((repo/dest).read_bytes(),(drafts/dest).read_bytes())
            self.assertEqual((repo/other).read_bytes(),b'old upcoming')


if __name__ == '__main__':
    unittest.main()
