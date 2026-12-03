import json
import os
import time
import uuid
import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config
import base64

BUCKET_NAME = os.environ['BUCKET_NAME']
TABLE_NAME = os.environ['TABLE_NAME']

s3_client = boto3.client("s3", config=Config(signature_version="s3v4"))
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(TABLE_NAME)


GUEST_DAILY_LIMIT = 50


# reading user id from jwt token, or falling back to "guest" if not logged in
def get_user_id(event):
    auth = event.get("headers", {}).get("authorization", "").strip()

    if not auth:
        return "guest"

    try:
        token = auth.replace("Bearer", "").strip()
        payload = token.split(".")[1] + "=="
        claims = json.loads(base64.urlsafe_b64decode(payload))
        return claims.get("sub")
    except Exception:
        return None


def check_guest_limit(event):
    ip = event.get("requestContext", {}).get("http", {}).get("sourceIp", "unknown")
    today = time.strftime("%Y-%m-%d", time.gmtime())
    key = {"pk": f"GUEST_LIMIT#{ip}", "sk": f"DAY#{today}"}

    resp = table.get_item(Key=key)
    count = int(resp.get("Item", {}).get("count", 0))

    if count >= GUEST_DAILY_LIMIT:
        return False

    table.put_item(
        Item={
            **key,
            "count": count + 1,
            "ttl": int(time.time()) + 86400,
        }
    )
    return True


def lambda_handler(event,context):
    user_id = get_user_id(event)
    if not user_id:
        return{
            "statusCode": 401,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "Invalid login token. Please login again."})
        }

    http_method = event.get("requestContext",{}).get("http",{}).get("method", "")

    if http_method == "GET":
        image_id = (event.get("pathParameters") or {}).get("image_id")

        if not image_id:
            if user_id == "guest":
                return {
                    "statusCode": 401,
                    "headers": {"Content-Type": "application/json"},
                    "body": json.dumps({"error": "Login required to view history"}),
                }

            resp = table.query(
                KeyConditionExpression=Key("pk").eq(f"USER#{user_id}") & Key("sk").begins_with("IMAGE#")
            )
            items = [i for i in resp.get("Items", []) if i.get("status") == "Done"]
            items.sort(key=lambda x: int(x.get("created_at", 0)), reverse=True)

            history = []
            for item in items[:100]:
                conf = item.get("confidence")
                history.append({
                    "image_id": item.get("image_id"),
                    "character_name": item.get("character_name") or "-",
                    "model_source": item.get("model_source") or "-",
                    "confidence": int(conf) if conf is not None else None,
                    "status": item.get("status"),
                    "created_at": int(item.get("created_at", 0)),
                })

            return {
                "statusCode": 200,
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps({"items": history}),
            }

        responce = table.get_item(
            Key={
                "pk": f"USER#{user_id}",
                "sk": f"IMAGE#{image_id}"
            }
        )
        item = responce.get("Item")

        if not item:
            return{
                "statusCode": 404,
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps({"error": "Upload not found"})
            }


        conf = item.get("confidence")

        return{
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(
                {
                    "image_id": image_id,
                    "status": item.get("status"),
                    "character_name": item.get("character_name"),
                    "model_source": item.get("model_source"),
                    "confidence": int(conf) if conf is not None else None,
                }
            )
        }







    if user_id == "guest" and not check_guest_limit(event):
        return {
            "statusCode": 429,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": f"Guest limit reached ({GUEST_DAILY_LIMIT}/day). Please login to continue."})
        }

    image_id = str(uuid.uuid4())
    s3_key = f"uploads/{user_id}/{image_id}"
    now = int(time.time())

    item = {
        "pk": f"USER#{user_id}",
        "sk": f"IMAGE#{image_id}",
        "image_id": image_id,
        "s3_key": s3_key,
        "status": "pending",
        "created_at": now,
    }
    if user_id == "guest":
        item["ttl"] = now + 86400

    table.put_item(Item=item)

    upload_url = s3_client.generate_presigned_url(
        ClientMethod="put_object",
        Params={
            "Bucket":BUCKET_NAME,
             "Key":s3_key
             },

        ExpiresIn=300
    )

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({
            "image_id" : image_id,
            "s3_key" : s3_key,
            "upload_url": upload_url,
            "status": "pending",
     })
    }