"""External APIs, recognised by their SDK imports."""

EXTERNALS = [  # (id, label, import/usage pattern)
    ("bedrock", "AWS Bedrock", r"client-bedrock|bedrock-runtime|bedrock_runtime|BedrockRuntime|ChatBedrock|aws-sdk-go(-v2)?/service/bedrock|\baws_sdk_bedrock"),
    ("aws-s3", "AWS S3", r"@aws-sdk/client-s3|boto3\.client\(['\"]s3|aws-sdk-go(-v2)?/service/s3\b|\baws_sdk_s3\b"),
    ("aws-ses", "AWS SES", r"@aws-sdk/client-ses|client-sesv2|boto3\.client\(['\"]ses|aws-sdk-go(-v2)?/service/ses(v2)?\b|\baws_sdk_ses(v2)?\b"),
    ("aws-sqs", "AWS SQS", r"@aws-sdk/client-sqs|boto3\.client\(['\"]sqs|aws-sdk-go(-v2)?/service/sqs\b|\baws_sdk_sqs\b"),
    ("gcs", "Google Cloud Storage", r"['\"]cloud\.google\.com/go/storage['\"]|\bgoogle_cloud_storage::"),
    ("pubsub", "Google Pub/Sub", r"['\"]cloud\.google\.com/go/pubsub(/v2)?['\"]|\bgoogle_cloud_pubsub::"),
    ("openai", "OpenAI", r"from ['\"]openai['\"]|require\(['\"]openai['\"]\)|^\s*(from|import) openai"
     r"|github\.com/(openai/openai-go|sashabaranov/go-openai)|\basync_openai::"),
    ("anthropic", "Anthropic", r"@anthropic-ai/sdk|^\s*(from|import) anthropic|github\.com/anthropics/anthropic-sdk-go"),
    ("gemini", "Google Gemini", r"@google/genai|@google/generative-ai|google\.generativeai|from google import genai"),
    ("stripe", "Stripe", r"from ['\"]stripe['\"]|require\(['\"]stripe['\"]\)|^\s*import stripe|github\.com/stripe/stripe-go|^\s*use stripe::"),
    ("sendgrid", "SendGrid", r"@sendgrid/mail|^\s*(from|import) sendgrid|github\.com/sendgrid/sendgrid-go"),
    ("twilio", "Twilio", r"from ['\"]twilio['\"]|require\(['\"]twilio['\"]\)|^\s*(from|import) twilio|github\.com/twilio/twilio-go"),
    ("posthog", "PostHog", r"posthog-js|posthog-node|^\s*(from|import) posthog|github\.com/posthog/posthog-go"),
    ("sentry", "Sentry", r"@sentry/|sentry_sdk|github\.com/getsentry/sentry-go|\bsentry::init\("),
    ("firebase", "Firebase", r"firebase-admin|\bfirebase\.google\.com/go|from ['\"]firebase/"),
    ("google-oauth", "Google OAuth", r"google-auth-library|passport-google"),
]
