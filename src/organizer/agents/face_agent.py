"""Face & Relationship Agent: detects faces, extracts embeddings, clusters people."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from organizer.agents.base import AgentContext, BaseAgent
from organizer.models import FaceRecord

try:
    from insightface.app import FaceAnalysis  # type: ignore
except Exception:
    FaceAnalysis = None  # type: ignore

try:
    import torch  # type: ignore
    from facenet_pytorch import InceptionResnetV1, MTCNN  # type: ignore
except Exception:
    torch = None  # type: ignore
    InceptionResnetV1 = None  # type: ignore
    MTCNN = None  # type: ignore

try:
    import cv2  # type: ignore
    if not hasattr(cv2, "imread"):
        cv2 = None  # type: ignore
except Exception:
    cv2 = None  # type: ignore

try:
    from sklearn.cluster import DBSCAN  # type: ignore
except ImportError:
    DBSCAN = None  # type: ignore


def _cosine_cluster_fallback(vectors: np.ndarray, eps: float, min_samples: int) -> np.ndarray:
    """Pure-NumPy cosine distance clustering when scikit-learn is not installed."""
    n = len(vectors)
    if n == 0:
        return np.array([], dtype=int)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    normed = vectors / norms
    sim = normed @ normed.T
    dist = 1.0 - sim

    visited = np.zeros(n, dtype=bool)
    labels = np.full(n, -1, dtype=int)
    cluster_id = 0

    for i in range(n):
        if visited[i]:
            continue
        visited[i] = True
        neighbors = list(np.where(dist[i] <= eps)[0])
        if len(neighbors) < min_samples:
            continue
        labels[i] = cluster_id
        queue = list(neighbors)
        while queue:
            j = queue.pop(0)
            if not visited[j]:
                visited[j] = True
                j_neighbors = list(np.where(dist[j] <= eps)[0])
                if len(j_neighbors) >= min_samples:
                    queue.extend(j_neighbors)
            if labels[j] == -1:
                labels[j] = cluster_id
        cluster_id += 1
    return labels


class FaceAgent(BaseAgent):
    """Detects faces across photos & video keyframes and clusters them into people."""

    name = "FaceAgent"

    def __init__(self) -> None:
        self._backend = "none"
        self._insight_app: Any = None
        self._mtcnn: Any = None
        self._resnet: Any = None
        self._torch_device: str = "cpu"
        self._haar_cascade: Any = None
        self._init_backend()

    def _init_backend(self) -> None:
        if FaceAnalysis is not None:
            try:
                import os
                import onnxruntime as ort  # type: ignore

                # Expose PyTorch's bundled CUDA/cuDNN DLLs to ONNX Runtime on Windows
                if os.name == "nt" and torch is not None:
                    torch_lib = Path(torch.__file__).parent / "lib"
                    if torch_lib.exists():
                        os.add_dll_directory(str(torch_lib))

                # Only use InsightFace first when its CUDA provider actually loads (not falling back to CPU)
                providers = ort.get_available_providers()
                can_use_cuda = "CUDAExecutionProvider" in providers
                if can_use_cuda:
                    # Verify CUDA provider DLL actually loads (guards against missing cublasLt64_13.dll)
                    import ctypes
                    ort_capi = Path(ort.__file__).parent / "capi" / "onnxruntime_providers_cuda.dll"
                    if ort_capi.exists():
                        try:
                            ctypes.CDLL(str(ort_capi))
                        except OSError:
                            can_use_cuda = False

                if can_use_cuda:
                    app = FaceAnalysis(
                        name="buffalo_l",
                        allowed_modules=["detection", "recognition"],
                        providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
                    )
                    app.prepare(ctx_id=0, det_size=(480, 480))
                    self._insight_app = app
                    self._backend = "insightface"
                    return
            except Exception:
                pass

        if MTCNN is not None and InceptionResnetV1 is not None and torch is not None:
            try:
                dev = "cuda" if torch.cuda.is_available() else "cpu"
                self._torch_device = dev
                self._mtcnn = MTCNN(keep_all=True, min_face_size=40, device=dev)
                self._resnet = InceptionResnetV1(pretrained="vggface2").eval().to(dev)
                self._backend = "facenet_pytorch"
                return
            except Exception:
                pass

        if FaceAnalysis is not None:
            try:
                app = FaceAnalysis(
                    name="buffalo_l",
                    allowed_modules=["detection", "recognition"],
                    providers=["CPUExecutionProvider"],
                )
                app.prepare(ctx_id=-1, det_size=(480, 480))
                self._insight_app = app
                self._backend = "insightface"
                return
            except Exception:
                pass

        if cv2 is not None:
            try:
                cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
                if cascade_path.exists():
                    self._haar_cascade = cv2.CascadeClassifier(str(cascade_path))
                    self._backend = "opencv_haar"
                    return
            except Exception:
                pass

    def run(self, ctx: AgentContext) -> None:
        items = ctx.media_items
        total = len(items)
        if total == 0:
            return

        if self._backend == "none":
            ctx.report(
                self.name,
                total,
                total,
                "Face backend not installed (install insightface or opencv-python-headless). Skipping face clustering.",
            )
            return

        ctx.report(self.name, 0, total, f"Using face backend: {self._backend}")

        already_extracted = ctx.db.get_media_ids_with_faces()
        to_scan = [it for it in items if it.id is not None and it.id not in already_extracted]
        skipped = total - len(to_scan)
        if skipped:
            ctx.report(self.name, skipped, total, f"Skipped {skipped} already-extracted item(s)")

        def _detect_item(item_pair: tuple[int, Any]) -> tuple[Any, list[tuple[Path, dict[str, Any]]]]:
            idx_num, it = item_pair
            img_paths: list[Path] = []
            # Prefer fast cached thumbnail when available; avoids decoding 24-60MP DSLR files
            if it.thumb_path and Path(it.thumb_path).exists():
                img_paths.append(Path(it.thumb_path))
            elif it.media_type == "photo":
                img_paths.append(Path(it.file_path))
            else:
                kfs = ctx.keyframes_map.get(it.file_path, [])
                if kfs:
                    img_paths.extend(Path(k) for k in kfs[:1])
            found: list[tuple[Path, dict[str, Any]]] = []
            for p in img_paths:
                if not p.exists():
                    continue
                for face in self._detect_faces(p):
                    found.append((p, face))
            return it, found

        done = skipped
        updated_items = []
        pending_faces: list[FaceRecord] = []
        if to_scan:
            workers = 4 if self._backend == "opencv_haar" else 1
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_detect_item, (idx, it)) for idx, it in enumerate(to_scan, start=1)]
                for fut in as_completed(futures):
                    if ctx.should_stop():
                        ctx.report(self.name, done, total, "Stopped by user (progress saved)")
                        pool.shutdown(wait=False, cancel_futures=True)
                        break
                    item, found = fut.result()
                    done += 1
                    detected_count = 0
                    any_closed_eyes = False
                    for f_idx, (img_path, face) in enumerate(found):
                        face_thumb = self._save_face_crop(
                            img_path, face["bbox"], f"{item.sha256[:12]}_{item.id}_{f_idx}", ctx
                        )
                        record = FaceRecord(
                            media_id=item.id,
                            bbox=face["bbox"],
                            confidence=face["confidence"],
                            embedding=face["embedding"],
                            thumb_path=face_thumb,
                            eyes_open_score=face.get("eyes_open", 1.0),
                            smile_score=face.get("smile", 0.5),
                        )
                        pending_faces.append(record)
                        detected_count += 1
                        if record.eyes_open_score < 0.35:
                            any_closed_eyes = True
                    item.face_count = detected_count
                    item.has_closed_eyes = any_closed_eyes
                    updated_items.append(item)
                    if len(pending_faces) >= 100:
                        ctx.db.insert_faces_batch(pending_faces)
                        pending_faces.clear()
                    if done % 25 == 0 or done == total:
                        ctx.report(self.name, done, total, f"Scanned faces in {done}/{total} items")

        if pending_faces:
            ctx.db.insert_faces_batch(pending_faces)
        if updated_items:
            ctx.db.upsert_media_batch(updated_items)

        # Step 2: Incremental matching against user-named people first, then DBSCAN on unknowns
        all_faces = ctx.db.get_all_faces()
        if all_faces:
            centroids = ctx.db.get_named_person_centroids()
            sim_threshold = 0.58 if self._backend in ("insightface", "facenet_pytorch") else 0.84
            unmatched_faces = []

            for f in all_faces:
                if f.person_id is not None or not f.embedding:
                    continue
                vec = np.array(f.embedding, dtype=np.float32)
                norm = float(np.linalg.norm(vec))
                if norm > 0:
                    vec /= norm
                best_pid = None
                best_sim = -1.0
                for c in centroids:
                    if len(c["centroid"]) == len(vec):
                        sim = float(np.dot(vec, c["centroid"]))
                        if sim > best_sim:
                            best_sim = sim
                            best_pid = c["person_id"]
                if best_pid is not None and best_sim >= sim_threshold and f.id is not None:
                    ctx.db.assign_face_person(f.id, best_pid)
                else:
                    unmatched_faces.append(f)

            if unmatched_faces:
                target_dim = len(unmatched_faces[-1].embedding)
                compatible_faces = [f for f in unmatched_faces if len(f.embedding) == target_dim and target_dim > 0]
                if compatible_faces:
                    vectors = np.array([f.embedding for f in compatible_faces], dtype=np.float32)
                    eps = ctx.config.face_cosine_eps if self._backend in ("insightface", "facenet_pytorch") else 0.18
                    if DBSCAN is not None:
                        labels = DBSCAN(
                            eps=eps,
                            min_samples=ctx.config.face_min_samples,
                            metric="cosine",
                        ).fit_predict(vectors)
                    else:
                        labels = _cosine_cluster_fallback(vectors, eps=eps, min_samples=ctx.config.face_min_samples)

                    assignments = {f.id: int(lbl) for f, lbl in zip(compatible_faces, labels) if f.id is not None}
                    ctx.db.clear_auto_people_and_reassign(assignments)
                    n_clusters = len({int(l) for l in labels if l >= 0})
                    ctx.report(self.name, total, total, f"Clustered {len(compatible_faces)} faces into {n_clusters} people")

    @staticmethod
    def _imread_unicode(img_path: Path) -> Any:
        data = np.fromfile(str(img_path), dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size > 0 else None

    def _detect_faces(self, img_path: Path) -> list[dict[str, Any]]:
        if self._backend == "insightface" and self._insight_app is not None:
            bgr = self._imread_unicode(img_path)
            if bgr is None:
                return []
            results = []
            for face in self._insight_app.get(bgr):
                bbox = [int(v) for v in face.bbox]
                emb = face.embedding.astype(float).tolist()
                results.append({
                    "bbox": bbox,
                    "confidence": float(getattr(face, "det_score", 0.9)),
                    "embedding": emb,
                    "eyes_open": 1.0,
                    "smile": 0.6,
                })
            return results

        if self._backend == "facenet_pytorch" and self._mtcnn is not None and self._resnet is not None:
            try:
                with Image.open(img_path) as raw:
                    img = ImageOps.exif_transpose(raw).convert("RGB")
                boxes, probs = self._mtcnn.detect(img)
                if boxes is None:
                    return []
                # Filter high-confidence boxes once, then call extract() (avoids running MTCNN twice!)
                keep = [(b, p) for b, p in zip(boxes, probs) if p is None or p >= 0.85]
                if not keep:
                    return []
                keep_boxes = np.array([b for b, _ in keep], dtype=np.float32)
                aligned = self._mtcnn.extract(img, keep_boxes, save_path=None)
                if aligned is None:
                    return []
                if aligned.ndim == 3:
                    aligned = aligned.unsqueeze(0)
                with torch.no_grad():
                    embeddings = self._resnet(aligned.to(self._torch_device)).cpu().numpy()
                results = []
                for idx, (box, prob) in enumerate(keep):
                    if idx >= len(embeddings):
                        continue
                    x1, y1, x2, y2 = [int(max(0, v)) for v in box]
                    results.append({
                        "bbox": [x1, y1, x2, y2],
                        "confidence": float(prob) if prob is not None else 0.9,
                        "embedding": embeddings[idx].astype(float).tolist(),
                        "eyes_open": 1.0,
                        "smile": 0.5,
                    })
                return results
            except Exception:
                return []

        if self._backend == "opencv_haar" and self._haar_cascade is not None:
            bgr = self._imread_unicode(img_path)
            if bgr is None:
                return []
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            rects = self._haar_cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(48, 48))
            results = []
            for (x, y, w, h) in rects:
                crop = bgr[y:y + h, x:x + w]
                emb = self._lightweight_face_embedding(crop)
                results.append({
                    "bbox": [int(x), int(y), int(x + w), int(y + h)],
                    "confidence": 0.8,
                    "embedding": emb,
                    "eyes_open": 1.0,
                    "smile": 0.5,
                })
            return results
        return []

    @staticmethod
    def _lightweight_face_embedding(crop_bgr: np.ndarray) -> list[float]:
        """64-d normalized appearance embedding for OpenCV Haar fallback."""
        resized = cv2.resize(crop_bgr, (32, 32))
        hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
        hist_h = cv2.calcHist([hsv], [0], None, [16], [0, 180]).flatten()
        hist_s = cv2.calcHist([hsv], [1], None, [16], [0, 256]).flatten()
        gray_small = cv2.resize(cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY), (8, 4)).flatten().astype(np.float32)
        vec = np.concatenate([hist_h, hist_s, gray_small]).astype(np.float32)
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec /= norm
        return vec.tolist()

    @staticmethod
    def _save_face_crop(img_path: Path, bbox: list[int], tag: str, ctx: AgentContext) -> str:
        with Image.open(img_path) as raw:
            img = ImageOps.exif_transpose(raw).convert("RGB")
            w, h = img.size
            x1, y1, x2, y2 = bbox
            pad_x = max(0, int((x2 - x1) * 0.2))
            pad_y = max(0, int((y2 - y1) * 0.2))
            left = max(0, x1 - pad_x)
            top = max(0, y1 - pad_y)
            right = min(w, x2 + pad_x)
            bottom = min(h, y2 + pad_y)
            if right <= left or bottom <= top:
                return ""
            crop = img.crop((left, top, right, bottom))
            crop.thumbnail((160, 160), Image.Resampling.LANCZOS)
            out = ctx.config.thumbs_dir / f"face_{tag}.jpg"
            crop.save(out, "JPEG", quality=85)
            return str(out)
