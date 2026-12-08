# Use an official Python runtime as a parent image
FROM python:3.12-bookworm

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONWARNINGS="ignore:pkg_resources is deprecated as an API:UserWarning:coreapi.utils"

# Create a user to run your application
RUN groupadd -r myuser && useradd -r -g myuser myuser

# Set work directory
WORKDIR /code

# Install dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    default-libmysqlclient-dev \
    pkg-config \
    build-essential \
    gfortran \
    libopenblas-dev \
    liblapack-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /code/
COPY requirements-dev.txt /code/
RUN python -m pip install --upgrade pip "setuptools<81" wheel
# Use a NumPy wheel compatible with this Python version instead of building it.
RUN python -m pip install --no-build-isolation --only-binary=numpy -r requirements-dev.txt

# Copy project
COPY . /code/

# Change ownership of the /code directory
RUN chown -R myuser:myuser /code

# Collect static files
RUN python tark/manage.py collectstatic --noinput

# Load URL configuration during the build to catch incompatible API integrations.
RUN python tark/manage.py check --tag urls

# Gunicorn stores its control socket under the runtime user's home directory.
RUN install -d -m 0700 -o myuser -g myuser /home/myuser

# Use the created user to run the application
USER myuser
ENV HOME=/home/myuser

# Expose port
EXPOSE 8000

# Run gunicorn as the container's main process (used by Docker Compose; Kubernetes
# sets its own args in k8s/base/app/django-deployment.yaml).
# Sync workers, as in Kubernetes. Without a proxy in front (as in Kubernetes), a
# browser's idle spare connection holds a sync worker until the worker timeout
# (GUNICORN_TIMEOUT_SECONDS, read in gunicorn.conf.py), so run several or every
# request queues behind it. Extra gunicorn flags can be passed with GUNICORN_CMD_ARGS.
CMD ["gunicorn", "--config", "/code/gunicorn.conf.py", "--bind", "0.0.0.0:8000", \
     "--workers", "6", "tark.wsgi:application"]
# CMD ["python", "tark/manage.py", "runserver", "0.0.0.0:8000"]
