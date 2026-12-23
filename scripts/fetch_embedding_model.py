"""Download the optional local embedding model once, verify it, and write an int8 copy.

    pip install -r requirements-ml.txt
    python scripts/fetch_embedding_model.py            # writes .local/models/all-MiniLM-L6-v2

The model is sentence-transformers/all-MiniLM-L6-v2 (Apache-2.0) exported to ONNX by the Chroma project."""
import argparse
import hashlib
import shutil
import ssl
import tarfile
import tempfile
import urllib.request
from pathlib import Path

URL='https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz'
SHA256='913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3'
FILES=('model.onnx','tokenizer.json','config.json')

def certificates():
    """Python from python.org on macOS ships without root certificates; certifi comes with httpx."""
    context=ssl.create_default_context()
    if not context.cert_store_stats()['x509_ca']:
        import certifi
        context.load_verify_locations(certifi.where())
    return context

def main():
    ap=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out',default='.local/models/all-MiniLM-L6-v2'); ap.add_argument('--archive',help='use an already downloaded onnx.tar.gz')
    args=ap.parse_args(); out=Path(args.out); out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive=Path(args.archive) if args.archive else Path(tmp)/'onnx.tar.gz'
        if not args.archive:
            with urllib.request.urlopen(URL,timeout=120,context=certificates()) as response,open(archive,'wb') as f:shutil.copyfileobj(response,f)
        found=hashlib.sha256(archive.read_bytes()).hexdigest()
        if found!=SHA256:raise SystemExit(f'Checksum mismatch ({found}); nothing was installed')
        with tarfile.open(archive) as tar:
            for name in FILES:
                with tar.extractfile(f'onnx/{name}') as src,open(out/name,'wb') as dst:shutil.copyfileobj(src,dst)
    from onnxruntime.quantization import QuantType,quantize_dynamic
    quantize_dynamic(out/'model.onnx',out/'model.int8.onnx',weight_type=QuantType.QInt8)
    for path in sorted(out.iterdir()):print(f'{path} {path.stat().st_size/1e6:.1f} MB')

if __name__=='__main__':
    main()
