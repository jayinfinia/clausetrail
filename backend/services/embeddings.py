"""Optional local sentence embeddings (all-MiniLM-L6-v2, ONNX, CPU). Off unless EMBEDDING_MODEL_DIR is set.

Nothing is downloaded or sent anywhere at run time: the folder is prepared once by scripts/fetch_embedding_model.py,
which checks a pinned SHA-256. Without the folder or the packages in requirements-ml.txt, retrieval stays lexical."""
import os
import threading
from collections import OrderedDict
from pathlib import Path

MAX_TOKENS=256
CACHE_DOCUMENTS=1000

class EmbeddingUnavailable(Exception):
    pass

class Embedder:
    def __init__(self,folder,variant='int8',threads=None):
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as exc:
            raise EmbeddingUnavailable(f'Install requirements-ml.txt to use embeddings ({exc.name} is missing)') from None
        folder=Path(folder); path=folder/('model.int8.onnx' if variant=='int8' else 'model.onnx')
        if not path.is_file() or not (folder/'tokenizer.json').is_file():
            raise EmbeddingUnavailable(f'No {variant} embedding model in {folder}; run scripts/fetch_embedding_model.py')
        self.np=np; self.variant=variant
        self.tokenizer=Tokenizer.from_file(str(folder/'tokenizer.json'))
        self.tokenizer.enable_truncation(max_length=MAX_TOKENS); self.tokenizer.enable_padding()
        options=ort.SessionOptions(); options.intra_op_num_threads=threads or min(4,os.cpu_count() or 1); options.inter_op_num_threads=1
        options.enable_cpu_mem_arena=False  # with variable-length batches the arena keeps several hundred MB after import
        self.session=ort.InferenceSession(str(path),options,providers=['CPUExecutionProvider'])
        self.inputs={i.name for i in self.session.get_inputs()}

    def encode(self,texts,batch=8):
        """Unit-length mean-pooled vectors, one row per text. Batches are grouped by length to limit padding."""
        np=self.np; out=np.zeros((len(texts),384),dtype=np.float32)
        order=sorted(range(len(texts)),key=lambda i:len(texts[i]))
        for at in range(0,len(order),batch):
            rows=order[at:at+batch]; encoded=self.tokenizer.encode_batch([texts[i] for i in rows])
            ids=np.array([e.ids for e in encoded],dtype=np.int64); mask=np.array([e.attention_mask for e in encoded],dtype=np.int64)
            feed={'input_ids':ids,'attention_mask':mask,'token_type_ids':np.zeros_like(ids)}
            hidden=self.session.run(None,{k:v for k,v in feed.items() if k in self.inputs})[0]
            weight=mask[:,:,None].astype(np.float32); pooled=(hidden*weight).sum(1)/np.maximum(weight.sum(1),1e-9)
            out[rows]=pooled/np.maximum(np.linalg.norm(pooled,axis=1,keepdims=True),1e-12)
        return out

_embedder=None; _vectors:OrderedDict=OrderedDict(); _lock=threading.Lock()

def model_dir():
    return os.getenv('EMBEDDING_MODEL_DIR','').strip()

def enabled():
    return bool(model_dir())

def embedder():
    global _embedder
    with _lock:
        if _embedder is None:_embedder=Embedder(model_dir(),os.getenv('EMBEDDING_VARIANT','int8'))
        return _embedder

def _file(key):
    from backend import config
    return config.DATA/'embeddings'/f"{key}-{os.getenv('EMBEDDING_VARIANT','int8')}.npy"

def document_vectors(index):
    """Vectors of a document's windows, from memory, then disk, then the model. Keyed by content hash and window
    count, so edited text is never matched with old vectors."""
    import numpy as np
    key=(index.fingerprint,os.getenv('EMBEDDING_VARIANT','int8'))
    with _lock:
        found=_vectors.get(key)
        if found is not None:_vectors.move_to_end(key);return found
    path=_file(index.fingerprint); found=None
    try:
        found=np.load(path,allow_pickle=False).astype(np.float32)
        if found.shape!=(len(index.passages),384):found=None
    except (OSError,ValueError):pass
    if found is None:
        found=embedder().encode([p[2] for p in index.passages])
        path.parent.mkdir(parents=True,exist_ok=True); partial=path.with_name(f'{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp')
        with open(partial,'wb') as f:np.save(f,found.astype(np.float16))
        os.replace(partial,path)
    with _lock:
        _vectors[key]=found
        while len(_vectors)>CACHE_DOCUMENTS:_vectors.popitem(last=False)
    return found

def similarities(question,indexes):
    """Cosine similarity of the question to every window, in document order; None when no model is configured."""
    if not enabled():return None
    query=embedder().encode([question])[0]
    return [x for index in indexes if index.passages for x in (document_vectors(index)@query).tolist()]

def forget(fingerprint):
    from backend import config
    with _lock:
        for key in [k for k in _vectors if k[0]==fingerprint]:del _vectors[key]
    for path in (config.DATA/'embeddings').glob(f'{fingerprint}-*'):path.unlink(missing_ok=True)

def reset():
    global _embedder
    with _lock:_embedder=None; _vectors.clear()
