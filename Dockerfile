# Plant, optimizer, Python copy of the PLC and dashboard in one image.
FROM python:3.14-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# The power table takes some minutes. It is calculated here, before the other
# files are copied, so a change of the dashboard does not calculate it again.
COPY settings.py .
COPY plant plant
COPY inputs inputs
COPY optimizer optimizer
RUN mkdir data && python -c "from optimizer.power_table import load_table; load_table()"

COPY . .

RUN useradd --create-home student && chown -R student /app/data
USER student
EXPOSE 8060
CMD ["python", "-m", "dashboard.server", "--copy", "--host", "0.0.0.0"]
