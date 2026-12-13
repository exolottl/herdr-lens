"""External APIs, recognised by their SDK imports."""

EXTERNALS = [  # (id, label, import/usage pattern)
    ("bedrock", "AWS Bedrock", r"client-bedrock|bedrock-runtime|bedrock_runtime|BedrockRuntime|ChatBedrock"),
    ("aws-s3", "AWS S3", r"@aws-sdk/client-s3|boto3\.client\(['\"]s3"),
    ("aws-ses", "AWS SES", r"@aws-sdk/client-ses|client-sesv2|boto3\.client\(['\"]ses"),
    ("aws-sqs", "AWS SQS", r"@aws-sdk/client-sqs|boto3\.client\(['\"]sqs"),
    ("openai", "OpenAI", r"from ['\"]openai['\"]|require\(['\"]openai['\"]\)|^\s*(from|import) openai"),
    ("anthropic", "Anthropic", r"@anthropic-ai/sdk|^\s*(from|import) anthropic"),
    ("gemini", "Google Gemini", r"@google/genai|@google/generative-ai|google\.generativeai|from google import genai"),
    ("stripe", "Stripe", r"from ['\"]stripe['\"]|require\(['\"]stripe['\"]\)|^\s*import stripe"),
    ("sendgrid", "SendGrid", r"@sendgrid/mail|^\s*(from|import) sendgrid"),
    ("twilio", "Twilio", r"from ['\"]twilio['\"]|require\(['\"]twilio['\"]\)|^\s*(from|import) twilio"),
    ("posthog", "PostHog", r"posthog-js|posthog-node|^\s*(from|import) posthog"),
    ("sentry", "Sentry", r"@sentry/|sentry_sdk"),
    ("firebase", "Firebase", r"firebase-admin|from ['\"]firebase/"),
    ("google-oauth", "Google OAuth", r"google-auth-library|passport-google"),
]
