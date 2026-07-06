"""Tests for the AI agents' pure helpers (validation, scoring, filtering)."""

from app.agents.classifier_tasks import validate_classification
from app.agents.trend_tasks import heat_score
from app.services.idea_generation import filter_by_scores, validate_idea


class TestValidateClassification:
    def test_valid_payload_passes_through(self):
        result = validate_classification({
            "domain": "Embedded Systems",
            "tags": ["ESP32-P4", "Matter 1.5"],
            "novelty_score": 8,
            "commercial_potential": 6,
            "summary": "A new chip shipped.",
        })
        assert result["domain"] == "Embedded Systems"
        assert result["tags"] == ["ESP32-P4", "Matter 1.5"]
        assert result["novelty_score"] == 8
        assert result["summary"] == "A new chip shipped."

    def test_unknown_domain_falls_back(self):
        result = validate_classification({"domain": "Blockchain"})
        assert result["domain"] == "General Tech"

    def test_scores_clamped_to_1_10(self):
        result = validate_classification(
            {"novelty_score": 42, "commercial_potential": -3}
        )
        assert result["novelty_score"] == 10
        assert result["commercial_potential"] == 1

    def test_non_numeric_scores_default_to_1(self):
        result = validate_classification({"novelty_score": "breakthrough"})
        assert result["novelty_score"] == 1

    def test_tags_capped_at_five_and_stringified(self):
        result = validate_classification({"tags": [1, "two", "", "  ", 3, 4, 5, 6]})
        assert len(result["tags"]) <= 5
        assert all(isinstance(t, str) for t in result["tags"])

    def test_non_list_tags_become_empty(self):
        assert validate_classification({"tags": "a, b"})["tags"] == []

    def test_empty_summary_is_none(self):
        assert validate_classification({"summary": "  "})["summary"] is None


class TestHeatScore:
    def test_bigger_clusters_are_hotter(self):
        small = heat_score([8, 8, 8], 3)
        big = heat_score([8] * 10, 10)
        assert big > small

    def test_higher_novelty_is_hotter(self):
        dull = heat_score([2, 2, 2], 3)
        hot = heat_score([9, 9, 9], 3)
        assert hot > dull

    def test_empty_is_zero(self):
        assert heat_score([], 0) == 0.0


class TestValidateIdea:
    def test_valid_idea(self):
        idea = validate_idea({
            "title": "Edge AI Fleet Monitor",
            "description": "Monitor devices at the edge.",
            "difficulty": "medium",
            "tech_stack": ["ESP32", "MQTT"],
            "time_to_mvp": "6-8 weeks",
        })
        assert idea["title"] == "Edge AI Fleet Monitor"
        assert idea["difficulty"] == "Medium"  # normalised capitalisation
        assert idea["tech_stack"] == ["ESP32", "MQTT"]

    def test_missing_title_or_description_rejected(self):
        assert validate_idea({"description": "x"}) is None
        assert validate_idea({"title": "x"}) is None
        assert validate_idea("not a dict") is None

    def test_invalid_difficulty_dropped(self):
        idea = validate_idea(
            {"title": "T", "description": "D", "difficulty": "Impossible"}
        )
        assert idea["difficulty"] is None


class TestFilterByScores:
    IDEAS = [{"title": "A"}, {"title": "B"}, {"title": "C"}]

    def test_keeps_only_high_scores(self):
        scores = [{"score": 9}, {"score": 4}, {"score": 7}]
        kept = filter_by_scores(self.IDEAS, scores)
        assert [i["title"] for i in kept] == ["A", "C"]

    def test_plain_int_scores_supported(self):
        kept = filter_by_scores(self.IDEAS, [8, 6, 10])
        assert [i["title"] for i in kept] == ["A", "C"]

    def test_missing_scores_reject_conservatively(self):
        kept = filter_by_scores(self.IDEAS, [{"score": 9}])
        assert [i["title"] for i in kept] == ["A"]

    def test_unparseable_score_rejects(self):
        kept = filter_by_scores(self.IDEAS, [{"score": "great"}, 8, None])
        assert [i["title"] for i in kept] == ["B"]
