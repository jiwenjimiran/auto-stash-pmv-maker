FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install Flask for web interface
RUN pip install --no-cache-dir flask

# Copy application code
COPY . .

# Create directories for persistence
RUN mkdir -p /app/audio_tracks /app/output

# Expose web interface port
EXPOSE 5889

# Run the web interface
CMD ["python", "-m", "pmv_creator.web", "--host", "0.0.0.0", "--port", "5889"]
