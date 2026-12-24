import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import youtube_data_api as api
spec = importlib.util.spec_from_file_location("catalogue", Path(sys.path[0]) / "import-youtube-catalogue.py")
catalogue = importlib.util.module_from_spec(spec)
spec.loader.exec_module(catalogue)


class CatalogueTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "catalogue.json"
        self.old = {"generated_at":"2026-07-13T00:00:00+00:00","videos":[{"video_id":"abcdefghijk","title":"Old","url":"https://www.youtube.com/watch?v=abcdefghijk","position":0}]}
        self.path.write_text(json.dumps(self.old))

    def test_zero_live_records_cannot_pass_using_cache(self):
        before = self.path.read_bytes()
        with patch.object(catalogue, "fetch_text", return_value="<html>Consent required</html>"), patch.object(catalogue, "parse_html_fallback", return_value={"videos":[]}):
            with self.assertRaisesRegex(RuntimeError, "No live YouTube page entries"):
                catalogue.parse_youtube_page("https://www.youtube.com/@thedatasignal/videos", self.path)
        self.assertEqual(before, self.path.read_bytes())

    def modern_page(self, ids):
        def tile(identifier, title):
            return {"richItemRenderer":{"content":{"lockupViewModel":{
                "contentId":identifier,"contentType":"LOCKUP_CONTENT_TYPE_VIDEO",
                "metadata":{"lockupMetadataViewModel":{"title":{"content":title},
                    "metadata":{"contentMetadataViewModel":{"metadataRows":[{"metadataParts":[
                        {"text":{"content":"23","accessibilityLabel":"23 views"}},
                        {"text":{"content":"1 day ago","accessibilityLabel":"1 day ago"}}
                    ]} ]}}}},
                "contentImage":{"thumbnailViewModel":{"overlays":[{"thumbnailBottomOverlayViewModel":{"badges":[{"thumbnailBadgeViewModel":{"text":"4:07"}}]}}]}}
            }}}}
        entries=[tile(identifier,title) for identifier,title in ids]
        data={"contents":{"twoColumnBrowseResultsRenderer":{"tabs":[
            {"tabRenderer":{"title":"Videos","selected":True,"content":{"richGridRenderer":{"contents":entries}}}}
        ]}}}
        return "<script>var ytInitialData = "+json.dumps(data)+";</script>"

    def test_live_results_merge_with_old_records(self):
        self.old["videos"].append({"video_id":"00000000000","title":"Earlier","url":"https://www.youtube.com/watch?v=00000000000","position":1})
        self.path.write_text(json.dumps(self.old))
        html = self.modern_page([("12345678901","New video"),("abcdefghijk","Old")])
        with patch.object(catalogue, "fetch_text", return_value=html), patch.object(catalogue, "parse_html_fallback", return_value={"videos":[]}):
            data = catalogue.parse_youtube_page("https://www.youtube.com/@thedatasignal/videos", self.path)
        self.assertEqual([v["video_id"] for v in data["videos"]], ["12345678901", "abcdefghijk", "00000000000"])
        self.assertEqual(data["videos"][0]["view_count"],23)
        self.assertEqual(data["videos"][0]["duration_seconds"],247)

    def test_previously_known_publish_date_is_stable(self):
        date = "2026-05-01T00:00:00+00:00"
        self.old["videos"][0]["published_at"] = date
        self.old["videos"][0]["published_at_precision"] = "estimated-from-relative-age"
        self.path.write_text(json.dumps(self.old))
        html = self.modern_page([("abcdefghijk", "Old")])
        with patch.object(catalogue, "fetch_text", return_value=html), patch.object(catalogue, "parse_html_fallback", return_value={"videos":[]}):
            data = catalogue.parse_youtube_page("https://www.youtube.com/@thedatasignal/videos", self.path)
        self.assertEqual(data["videos"][0]["published_at"],date)

    def test_no_overlap_requires_full_backfill(self):
        html = self.modern_page([("12345678901","New video")])
        with patch.object(catalogue, "fetch_text", return_value=html), patch.object(catalogue, "parse_html_fallback", return_value={"videos":[]}):
            with self.assertRaisesRegex(RuntimeError, "No overlap"):
                catalogue.parse_youtube_page("https://www.youtube.com/@thedatasignal/videos", self.path)

    def test_wrong_selected_tab_rejected(self):
        html = self.modern_page([("abcdefghijk","Old")]).replace('"Videos"', '"Home"')
        with patch.object(catalogue, "fetch_text", return_value=html), patch.object(catalogue, "parse_html_fallback", return_value={"videos":[]}):
            with self.assertRaisesRegex(RuntimeError, "selected Videos tab"):
                catalogue.parse_youtube_page("https://www.youtube.com/@thedatasignal/videos", self.path)

    def test_identical_records_do_not_advance_timestamp(self):
        before = self.path.read_bytes()
        catalogue.write_output({**self.old,"generated_at":"2026-12-24T00:00:00+00:00","source_mode":"youtube-page-fallback"}, self.path)
        self.assertEqual(before, self.path.read_bytes())

    def test_real_change_writes_new_records(self):
        updated = {**self.old, "videos":[{**self.old["videos"][0],"title":"Updated"}]}
        catalogue.write_output(updated, self.path)
        self.assertEqual(json.loads(self.path.read_text()), updated)

    def test_api_paginates_filters_private_and_upcoming_and_sorts(self):
        def info(identifier, published, privacy="public", live="none"):
            return {"id":identifier,"snippet":{"channelId":"channel","title":identifier,"description":"A description","publishedAt":published,"liveBroadcastContent":live},"status":{"privacyStatus":privacy},"contentDetails":{"duration":"PT1H2M3S"},"statistics":{"viewCount":"23"}}
        page1 = {"items":[{"contentDetails":{"videoId":x}} for x in ("abcdefghijk","12345678901")], "nextPageToken":"next"}
        page2 = {"items":[{"contentDetails":{"videoId":x}} for x in ("ABCDEFGHIJK","22222222222","abcdefghijk")]}
        channel = {"items":[{"id":"channel","snippet":{"title":"The Data Signal"},"contentDetails":{"relatedPlaylists":{"uploads":"uploads"}}}]}
        video_result = {"items":[info("abcdefghijk","2026-12-01T00:00:00Z"),info("12345678901","2026-12-20T00:00:00Z"),info("ABCDEFGHIJK","2026-12-21T00:00:00Z","unlisted"),info("22222222222","2026-12-25T00:00:00Z",live="upcoming")]}
        with patch.object(api, "api_get", side_effect=[channel,page1,page2,video_result]) as request:
            data = api.import_public_uploads("https://www.youtube.com/@thedatasignal/videos", "dummy", catalogue.summarize_description)
        self.assertEqual([v["video_id"] for v in data["videos"]], ["12345678901","abcdefghijk"])
        self.assertEqual(data["videos"][0]["duration_seconds"],3723)
        self.assertEqual(request.call_args_list[2].kwargs["pageToken"],"next")
        self.assertEqual(data["source_mode"],"youtube-data-api")

    def test_api_empty_uploads_fail(self):
        channel={"items":[{"id":"channel","contentDetails":{"relatedPlaylists":{"uploads":"uploads"}}}]}
        with patch.object(api, "api_get", side_effect=[channel,{"items":[]}]):
            with self.assertRaisesRegex(RuntimeError,"no uploads"):
                api.import_public_uploads("https://www.youtube.com/@thedatasignal/videos","dummy",str)

    def test_api_failure_does_not_expose_secret(self):
        from urllib.error import HTTPError
        with patch.object(api, "urlopen", side_effect=HTTPError("https://example.test/?key=dummy",403,"Forbidden",{},None)):
            with self.assertRaisesRegex(RuntimeError,"HTTP 403") as error:
                api.api_get("channels","dummy",part="snippet")
        self.assertNotIn("dummy",str(error.exception))

if __name__ == "__main__":
    unittest.main()
