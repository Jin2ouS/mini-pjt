REGION = "us-east-1"
SONNET = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
HAIKU = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
TITAN = "amazon.titan-embed-text-v2:0"


def bedrock_models():
    """운영 호출에서만 Bedrock 모델과 임베딩을 생성한다."""
    from botocore.config import Config
    from langchain_aws import BedrockEmbeddings, ChatBedrockConverse

    config = Config(connect_timeout=3, read_timeout=10, retries={"total_max_attempts": 1})
    chat = ChatBedrockConverse(model=SONNET, region_name=REGION, temperature=0, max_tokens=500, config=config)
    judge = ChatBedrockConverse(model=HAIKU, region_name=REGION, temperature=0, max_tokens=900, config=config)
    embeddings = BedrockEmbeddings(model_id=TITAN, region_name=REGION, config=config)
    return chat, judge, embeddings
