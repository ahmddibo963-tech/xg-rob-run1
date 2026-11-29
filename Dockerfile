# XG ROB RUN — صورة النشر السحابي (Render / Railway / أي استضافة تدعم Docker)
# البوت + لوحة التحكم يشتغلون بنفس العملية — منفذ HTTP واحد يخدم الاثنين.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DASHBOARD_HOST=0.0.0.0 \
    DASHBOARD_PORT=8080

# ffmpeg إجباري للموسيقى والقرآن — و libopus0 لضمان كوديك الصوت
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libopus0 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8080
CMD ["python", "app.py"]
