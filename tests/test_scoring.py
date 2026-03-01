from processing.scoring import compute_scores
from datetime import datetime, timedelta


def test_compute_scores():
    score = compute_scores(10, 20, datetime.utcnow() - timedelta(days=1), 8.0)
    assert 0 <= score <= 1
