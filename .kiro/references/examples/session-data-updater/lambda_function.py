"""Contact-flow Lambda that writes custom data onto a Q in Connect AI agent session,
so {{$.Custom.<KEY>}} resolves in an orchestration AI prompt.

Populating {{$.Custom.*}} is ONLY possible via the qconnect UpdateSessionData API
(verified: adminguide/ai-agent-session.html). Lex session attributes and contact
attributes do NOT populate it.

SELF-CONTAINED: needs no flow input parameters. Everything is derived from the
ContactFlowEvent's ContactId:
  - phone number  -> Details.ContactData.Attributes.phone_number
                     (falls back to CustomerEndpoint.Address)
  - contactId/instance -> from the event
  - session        -> DescribeContact(contactId).WisdomInfo.SessionArn
  - assistantId + sessionId -> parsed from that session ARN
      arn:...:session/<assistantId>/<sessionId>

Optionally, any key/value you DO pass as a flow parameter is also written as a
Custom key (e.g. customerName), in addition to phone_number.

Placement: put this "Invoke AWS Lambda function" block AFTER the block that creates
the Q in Connect session (CreateWisdomSession, i.e. your AI-agent config) and BEFORE
ConnectParticipantWithLexBot, so WisdomInfo is populated and the value exists at the
agent's first inference.

IAM (this function's role): connect:DescribeContact + qconnect:UpdateSessionData.
Also associate the function with the Connect instance so the flow can invoke it.
"""
import json
import logging

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

connect = boto3.client("connect")
qc = boto3.client("qconnect")

_RESERVED = {"assistantId", "sessionArn", "sessionId"}


def lambda_handler(event, context):
    logger.info("Received event: %s", json.dumps(event, default=str))

    details = event.get("Details") or {}
    contact = details.get("ContactData") or {}
    params = details.get("Parameters") or {}

    contact_id = contact.get("ContactId")
    instance_arn = contact.get("InstanceARN", "")
    instance_id = instance_arn.split("/")[-1]
    logger.info("contactId=%s instanceId=%s", contact_id, instance_id)

    if not contact_id or not instance_id:
        logger.error("Missing ContactId/InstanceARN in event.")
        return {"status": "error", "error": "Missing ContactId/InstanceARN in event."}

    # Phone number straight from the event (no parameter needed).
    attrs = contact.get("Attributes") or {}
    phone = attrs.get("phone_number") or (contact.get("CustomerEndpoint") or {}).get("Address")
    logger.info("phone_number resolved from event: %s", phone)

    # Resolve the Q in Connect session for this contact.
    try:
        resp = connect.describe_contact(InstanceId=instance_id, ContactId=contact_id)
    except Exception:
        logger.exception("describe_contact failed for contactId=%s", contact_id)
        return {"status": "error", "error": "describe_contact failed"}

    wisdom = (resp.get("Contact") or {}).get("WisdomInfo") or {}
    session_arn = wisdom.get("SessionArn")
    logger.info("WisdomInfo.SessionArn=%s", session_arn)

    if not session_arn:
        logger.error(
            "No WisdomInfo.SessionArn - the block must run AFTER the AI-agent/"
            "CreateWisdomSession block. WisdomInfo=%s", json.dumps(wisdom, default=str)
        )
        return {"status": "error", "error": "No WisdomInfo.SessionArn on contact yet."}

    # arn:...:session/<assistantId>/<sessionId>
    try:
        assistant_id, session_id = session_arn.split(":session/")[-1].split("/")[:2]
    except ValueError:
        logger.exception("Could not parse assistantId/sessionId from ARN: %s", session_arn)
        return {"status": "error", "error": "Unparseable session ARN."}
    logger.info("Parsed assistantId=%s sessionId=%s", assistant_id, session_id)

    # Build the session data: phone_number by default + any extra flow params.
    data = []
    if phone:
        data.append({"key": "phone_number", "value": {"stringValue": str(phone)}})
    for k, v in params.items():
        if k not in _RESERVED and v not in (None, ""):
            data.append({"key": k, "value": {"stringValue": str(v)}})

    if not data:
        logger.warning("No data to write (no phone_number and no extra params).")
        return {"status": "ok", "keysSet": ""}

    logger.info("Calling UpdateSessionData with keys=%s", [d["key"] for d in data])
    try:
        qc.update_session_data(assistantId=assistant_id, sessionId=session_id, data=data)
    except Exception:
        logger.exception(
            "update_session_data failed (assistantId=%s sessionId=%s)", assistant_id, session_id
        )
        return {"status": "error", "error": "update_session_data failed"}

    keys = ",".join(d["key"] for d in data)
    logger.info("UpdateSessionData succeeded for sessionId=%s keys=%s", session_id, keys)
    # NOTE: the flow block uses ResponseType=STRING_MAP, so every value returned here
    # MUST be a string (no lists / nested objects), or Connect reports
    # "The Lambda Function Returned An Error" even on a successful run.
    return {"status": "ok", "sessionId": session_id, "keysSet": keys}
