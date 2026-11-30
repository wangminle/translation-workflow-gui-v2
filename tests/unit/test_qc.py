from server.services.qc import QCService


class StubGateway:
    def bridge(self, op, payload, *, timeout=0):
        return {"pairs": [
            {"cn": "观点", "en": "viewpoint", "options": ["viewpoint"],
             "suspect_spelling": False},
            {"cn": "章一", "en": "Chapter One", "options": ["Chapter One"],
             "suspect_spelling": True},
        ]}


def codes(resp):
    return {f.code for f in resp.findings}


def test_empty_translation_blocks():
    resp = QCService(StubGateway()).check("   ")
    assert resp.blocked
    assert "Q001" in codes(resp)


def test_residual_chinese_is_error():
    resp = QCService(StubGateway()).check("This is 中文 text.")
    assert resp.blocked
    finding = next(f for f in resp.findings if f.code == "Q002")
    assert finding.span == [8, 10]


def test_unbalanced_underline_and_bold():
    resp = QCService(StubGateway()).check("A <u>word and **bold text.")
    assert "Q003" in codes(resp)
    assert "Q008" in codes(resp)
    assert resp.blocked


def test_valid_bold_is_not_an_error():
    resp = QCService(StubGateway()).check("He said **hello** to her.")
    assert "Q008" not in codes(resp)
    assert not resp.blocked


def test_glossary_miss_and_suspect():
    resp = QCService(StubGateway()).check("This is a basic idea.", cn="观点")
    assert "Q010" in codes(resp)
    resp2 = QCService(StubGateway()).check("Chapter One", cn="章一")
    assert "Q011" in codes(resp2)
    assert not resp2.blocked


def test_punctuation_and_quotes():
    resp = QCService(StubGateway()).check('He said “hello and left')
    assert "Q004" in codes(resp)
    resp2 = QCService(StubGateway()).check("Text with (unclosed")
    assert "Q005" in codes(resp2)


def test_plain_text_has_no_errors():
    resp = QCService(StubGateway()).check(
        "The first paragraph explains the idea in plain English.")
    assert resp.error_count == 0
    assert resp.elapsed_ms < 100
