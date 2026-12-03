import os
import time
import json
import io
from PIL import Image
import urllib.parse
import boto3
import numpy as np
import onnxruntime as ort
from pathlib import Path
from google import genai
from google.genai import types
from google.oauth2 import service_account
from datetime import datetime, timezone
from google.auth.transport.requests import AuthorizedSession


GEMINI_MODEL = "gemini-3.5-flash-lite"


GCP_CREDENTIALS = service_account.Credentials.from_service_account_info(
    json.loads(os.environ["GCP_SA_KEY"]),
    scopes=["https://www.googleapis.com/auth/cloud-platform"]
)

GENAI_CLIENT = genai.Client(
    vertexai= True,
    project= os.environ["GCP_PROJECT_ID"],
    location = "global",
    credentials = GCP_CREDENTIALS,
    http_options=types.HttpOptions(
        timeout=10000,
        retry_options=types.HttpRetryOptions(attempts=2)
    )
)

GCS_ANALYTICS_BUCKET = os.environ.get("GCP_ANALYTICS_BUCKET", "")
GCS_SESSION = AuthorizedSession(GCP_CREDENTIALS)



TABLE_NAME = os.environ["TABLE_NAME"]
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(TABLE_NAME)
s3 = boto3.client("s3")


# Load model and classes at startup, can be reused for warm starts
BASE_DIR = Path(__file__).resolve().parent
CLASSES = json.loads((BASE_DIR / "classes.json").read_text())
SESSION = ort.InferenceSession(str(BASE_DIR / "sharingan_ai.onnx"))

MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
CONFIDENCE_THRESHOLD = 0.85


# preparing image for model
def preprocess(image_bytes):
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    img = img.resize((224, 224), Image.BILINEAR)
    arr = np.asarray(img, dtype=np.float32) / 255
    arr = (arr-MEAN)/STD
    return arr.transpose(2,0,1) [None, ...]


# convert logits to percentage
def softmax(logits):
    exp = np.exp(logits - np.max(logits))
    return exp / exp.sum()


#predicting with gemini
def predict_with_gemini(image_bytes):
    try:
        img = Image.open(io.BytesIO(image_bytes))
        img.thumbnail((1024,1024))

        prompt = (
            "Identify the anime character in this image. "
            "Reply with ONLY 'Character Name' (e.g. 'Roronoa Zoro'), or 'Unknown'."        )

        response = GENAI_CLIENT.models.generate_content(
            model = GEMINI_MODEL,
            contents = [img, prompt],
            config = types.GenerateContentConfig(
                temperature = 0.0,
            )
        )

        return (response.text or "Unknown").strip()
    except Exception as e:
        print(f"Gemini error: {e}")
        return "Unknown"


# predicting character
def predict_character(image_bytes):
    input_image = preprocess(image_bytes)
    logits = SESSION.run(None, {"input": input_image})[0][0]
    probabilities = softmax(logits)

    best_guess_idx = int(np.argmax(probabilities))
    confidence = float(probabilities[best_guess_idx])
    predicted = CLASSES[best_guess_idx]

    if confidence < CONFIDENCE_THRESHOLD or predicted == "other_unknown":
        return predict_with_gemini(image_bytes), confidence, "gemini"
    
    return predicted, confidence, "local model"


#exporting to gcs for analytics
def export_to_gcs(image_id, user_id, character_name, model_source, confidence, latency_ms):
    if not GCS_ANALYTICS_BUCKET:
        return
    
    try:
        event_data = {
            "image_id": image_id,
            "user_id": user_id,
            "character_name": character_name,
            "model_source": model_source,
            "confidence": round(confidence,4),
            "latency_ms": latency_ms,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

        url = f"https://storage.googleapis.com/upload/storage/v1/b/{GCS_ANALYTICS_BUCKET}/o"
        object_name = f"events/{image_id}.json"

        response = GCS_SESSION.post(
            url,
            params = {
                "uploadType": "media",
                "name": object_name
            },
            headers = {
                "Content-Type": "application/json"
            },
            data = (json.dumps(event_data) + "\n").encode("utf-8"),
            timeout = 5,
        )
        response.raise_for_status()

        print(f"Exported analytics to GCS: {object_name}")
    
    except Exception as e:
        print(f"Analytics export failed: {e}")


def lambda_handler(event,context):

    for record in event.get("Records",[]):
        bucket_name = record["s3"]["bucket"]["name"]
        raw_key = record["s3"]["object"]["key"]
        s3_key = urllib.parse.unquote_plus(raw_key)

        print(f"Processing file: {s3_key}")

        parts = s3_key.split("/")
        if len(parts) !=3:
            print(f"Skipping wrong path: {s3_key}")
            continue

        _, user_id, image_id = parts

        resource = s3.get_object(Bucket=bucket_name, Key=s3_key)
        image_bytes = resource["Body"].read()

        start_time = time.perf_counter()
        character_name, confidence, model_source = predict_character(image_bytes)
        latency_ms = int((time.perf_counter() - start_time) * 1000)
        print(f"Prediction: {character_name} ({model_source}, {confidence * 100:.1f}%, {latency_ms}ms)")  

        table.update_item(
            Key={
                "pk": f"USER#{user_id}",
                "sk": f"IMAGE#{image_id}"
            },

            UpdateExpression="SET #st= :status, character_name= :char, model_source = :src, confidence = :conf, updated_at= :now",
            ExpressionAttributeNames={
                "#st": "status"
            },
            ExpressionAttributeValues={
                ":status": "Done",
                ":char": character_name,
                ":src" : model_source,
                ":conf": int(round(confidence * 100)),
                ":now" : int(time.time())
            }
        )
        print(f"Updated image {s3_key} is complete")

        export_to_gcs(
            image_id = image_id,
            user_id = user_id,
            character_name = character_name,
            model_source = model_source,
            confidence = confidence,
            latency_ms = latency_ms
        )

    return {
    "statusCode":200,
    "status":"success",
    }
