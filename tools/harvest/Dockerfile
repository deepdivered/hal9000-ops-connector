FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pymupdf pypdf numpy opencv-python-headless pytesseract rapidocr-onnxruntime
# Self-test at build time: both engines must load offline (RapidOCR ships its PaddleOCR models in the wheel)
RUN python -c "from rapidocr_onnxruntime import RapidOCR; RapidOCR(); import pytesseract; print(pytesseract.get_tesseract_version())"
WORKDIR /app
COPY pages.py monsters.py harvest.py /app/
ENTRYPOINT ["python"]
