from collections import Counter
import math
import os
import re

from utils.loader import load_json

STOPWORDS = {
    "a", "an", "the", "is", "are", "for", "in", "on", "to", "of", "and", "or", "with",
    "me", "my", "want", "show", "find", "best", "good", "something", "movie", "movies",
    "cinema", "which", "has", "under", "hours", "hour", "mins", "min", "near", "book",
}


def _tokenize(text):
    tokens = re.findall(r"[a-z0-9]+", str(text or "").lower())
    return [t for t in tokens if len(t) > 1 and t not in STOPWORDS]


def _extract_duration_limit(query):
    q = query.lower()
    m_hr = re.search(r"under\s+(\d+(?:\.\d+)?)\s*(?:hr|hrs|hour|hours)", q)
    if m_hr:
        return int(float(m_hr.group(1)) * 60)
    m_min = re.search(r"under\s+(\d+)\s*(?:min|mins|minute|minutes)", q)
    if m_min:
        return int(m_min.group(1))
    return None


def _build_tfidf_scores(query_tokens, docs):
    if not docs or not query_tokens:
        return [0.0] * len(docs)

    doc_tokens = [_tokenize(d) for d in docs]
    n = len(docs)
    df = Counter()
    for toks in doc_tokens:
        for t in set(toks):
            df[t] += 1

    idf = {t: math.log((n + 1) / (df[t] + 1)) + 1.0 for t in df}

    def vec(toks):
        tf = Counter(toks)
        total = max(len(toks), 1)
        return {t: (c / total) * idf.get(t, 1.0) for t, c in tf.items()}

    q_vec = vec(query_tokens)
    q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

    scores = []
    for toks in doc_tokens:
        d_vec = vec(toks)
        d_norm = math.sqrt(sum(v * v for v in d_vec.values())) or 1.0
        dot = sum(q_vec[t] * d_vec[t] for t in q_vec if t in d_vec)
        scores.append(dot / (q_norm * d_norm))
    return scores


def search_movies_rag(query, top_k=5, only_now_showing=False, language=None, max_duration=None, data_dir="data"):
    """Local TF-IDF RAG retrieval over movie titles, genres, synopses, languages, and tags."""
    movies = load_json(os.path.join(data_dir, "movies.json")).get("movies", [])
    if only_now_showing:
        movies = [m for m in movies if m.get("status", "").lower() == "now showing"]

    inferred_dur = max_duration if max_duration is not None else _extract_duration_limit(query)
    if inferred_dur is not None:
        movies = [m for m in movies if int(m.get("duration", 999)) <= inferred_dur]

    if language:
        lang_norm = language.strip().lower()
        movies = [m for m in movies if m.get("language", "").lower() == lang_norm]

    if not movies:
        return []

    docs = [
        " ".join([
            m.get("title", ""),
            m.get("genre", ""),
            m.get("genre", ""),  # boost genre
            m.get("language", ""),
            m.get("rating", ""),
            m.get("synopsis", ""),
            " ".join(m.get("tags", [])),
            " ".join(m.get("tags", [])),  # boost semantic tags
        ])
        for m in movies
    ]
    q_tokens = _tokenize(query)
    scores = _build_tfidf_scores(q_tokens, docs)

    ranked = sorted(
        zip(scores, movies),
        key=lambda item: (item[0], 1 if item[1].get("status") == "Now Showing" else 0),
        reverse=True,
    )
    results = []
    for score, movie in ranked[:top_k]:
        if score > 0 or not q_tokens:
            entry = dict(movie)
            entry["score"] = round(score, 4)
            results.append(entry)
    return results


def search_theatres_rag(query, city=None, top_k=5, data_dir="data"):
    """Local TF-IDF RAG retrieval over theatres, cities, formats (IMAX/Dolby/4DX), and amenities."""
    theatres = load_json(os.path.join(data_dir, "theatres.json")).get("theatres", [])
    screens = load_json(os.path.join(data_dir, "screens.json")).get("screens", [])

    formats_by_theatre = {}
    for sc in screens:
        formats_by_theatre.setdefault(sc["theatre_id"], set()).add(sc.get("format", "2D"))

    if city:
        c_norm = city.strip().lower()
        theatres = [t for t in theatres if t.get("city", "").lower() == c_norm]

    if not theatres:
        return []

    docs = [
        " ".join([
            t.get("theatre_name", ""),
            t.get("city", ""),
            t.get("address", ""),
            " ".join(t.get("amenities", [])),
            " ".join(sorted(formats_by_theatre.get(t["theatre_id"], set()))),
        ])
        for t in theatres
    ]
    q_tokens = _tokenize(query)
    scores = _build_tfidf_scores(q_tokens, docs)

    ranked = sorted(zip(scores, theatres), key=lambda item: item[0], reverse=True)
    results = []
    for score, theatre in ranked[:top_k]:
        entry = dict(theatre)
        entry["formats"] = sorted(formats_by_theatre.get(theatre["theatre_id"], set()))
        entry["score"] = round(score, 4)
        results.append(entry)
    return results
