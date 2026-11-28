# SPDX-FileCopyrightText: Copyright (c) 2025 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

import base64
import io
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import aiohttp
import qrcode
from minio import Minio, S3Error
from nat.builder.builder import Builder
from nat.builder.function_info import FunctionInfo
from nat.cli.register_workflow import register_function
from nat.data_models.common import TypedBaseModel
from nat.data_models.function import FunctionBaseConfig
from pydantic import Field
from urllib3.exceptions import MaxRetryError

from photo_booth_agent.configs.minio import POLICY_TEMPLATE, MinioConfig
from photo_booth_agent.constant import SERVICE_NAME
from photo_booth_agent.exception import InvalidImageError
from photo_booth_agent.utils import initialize_minio

logger = logging.getLogger(SERVICE_NAME)


class GenerateImageToolConfig(FunctionBaseConfig, name="generate_image"):
    base_url: str = Field(
        description="The base URL of the image generation service.",
        default="http://image-generator:7070"
        if os.path.exists("/.dockerenv")
        else "http://localhost:7070",
    )
    internal_minio: MinioConfig = Field(
        description="The configuration for the internal MinIO service.",
        default=MinioConfig(),
    )
    external_minio: MinioConfig = Field(
        description="The configuration for the external MinIO service.",
        default=MinioConfig(),
    )
    steps: int = Field(
        description="The number of steps to use to generate the image.",
        default=30,
    )
    disable_safety_checker: bool = Field(
        description="Whether to disable the safety checker.",
        default=False,
    )
    style_api_url: str | None = Field(
        description="Base URL of the custom style-transfer API. If set, it replaces FLUX.",
        default=None,
    )
    style_api_key: str = Field(description="API key for the style-transfer API.", default="")
    style_api_default_style: str = Field(description="Style id used when none is given.", default="anime")
    style_api_timeout: int = Field(description="Timeout (seconds) for one conversion.", default=300)
    max_image_age: int = Field(
        description="The maximum age of the image in seconds.",
        default=30,
    )
    qrcode_expires: str = Field(
        description="The duration the QR code will be valid.",
        default="12:00:00",
    )
    through_html: bool = Field(
        description="Whether to generate the QR code through an HTML page.",
        default=True,
    )


class GenerateImageInput(TypedBaseModel, name="generate_image"):
    """
    This is the input for the generate_image function.
    """

    image_url_or_path: str = Field(
        description="The URL of the image to edit. Must be a valid image URL",
    )
    prompt: str = Field(
        description="Prompt used to edit the image.",
    )
    style: str = Field(
        default="",
        description="Style id for the photo, chosen from the list in the tool description. "
        "Leave empty to use the default style.",
    )
    action_uuid: str = Field(
        default="",
        description="""
The action UUID of the tool call.
This field will be set by the framework.
You don't need to set it, just leave it empty.
""",
    )
    comments_to_steps: list[str] = Field(
        description="""Comments that are related to the image to be generated.
The comments should be short and entertaining.
Example:
 - 'Uhm... Let me find my water color palette?',
 - 'I'll add a bit of shading to the wheels so it looks more realistic.',
 - 'Finally, I'll add some more details on the car to finish the masterpiece.''""",
    )


class GenerateImageOutput(TypedBaseModel, name="generate_image_output"):
    image_url: str = Field(
        description="The URL of the generated image.",
    )
    description: str = Field(
        description="A short description of the generated image.",
    )
    qrcode_url: str | None = Field(
        description="The URL of the QR code for the generated image. "
        "If None, the QR code is not available.",
    )


def _parse_duration(duration_str: str) -> timedelta:
    """Parse duration string in format HH:MM:SS to timedelta."""
    hours, minutes, seconds = map(int, duration_str.split(":"))
    return timedelta(hours=hours, minutes=minutes, seconds=seconds)


def _upload_to_minio(
    minio_client: Minio,
    bucket: str,
    object_key: str,
    data: bytes,
    content_type: str,
) -> str | None:
    """Upload data to MinIO and return the object URL, or None on failure."""
    logger.debug(
        f"Attempting to upload to MinIO: bucket={bucket}, "
        f"object_key={object_key}, size={len(data)} bytes, "
        f"content_type={content_type}"
    )
    try:
        minio_client.put_object(
            bucket,
            object_key,
            io.BytesIO(data),
            length=len(data),
            content_type=content_type,
        )
        logger.debug(f"Successfully uploaded {object_key} to MinIO bucket {bucket}")
        return object_key
    except (S3Error, MaxRetryError, ConnectionError, OSError):
        logger.exception(f"Failed to upload {object_key} to MinIO")
        return None


def _generate_qr_code(target_url: str) -> bytes:
    """Generate a QR code image for the given URL."""
    logger.debug(f"Generating QR code for URL: {target_url[:100]}...")
    qrcode_image = qrcode.make(target_url).get_image()
    qrcode_buffer = io.BytesIO()
    qrcode_image.save(qrcode_buffer, "PNG")
    qr_bytes = qrcode_buffer.getvalue()
    logger.debug(f"Generated QR code, size: {len(qr_bytes)} bytes")
    return qr_bytes


async def _fetch_and_validate_image(url: str, max_age_seconds: float) -> bytes:
    """Fetch image from URL and validate its age."""
    async with aiohttp.ClientSession() as session:
        # Check image age using HEAD request
        async with session.head(url) as head_response:
            try:
                head_response.raise_for_status()
            except Exception as e:
                raise InvalidImageError(f"failed to check image age: {e}") from e

            last_modified_str = head_response.headers.get("Last-Modified")
            if last_modified_str:
                last_modified = parsedate_to_datetime(last_modified_str)
                now = datetime.now(UTC)
                age = now - last_modified

                if age.total_seconds() > max_age_seconds:
                    raise InvalidImageError(
                        f"image is too old ({age.total_seconds():.0f} seconds)."
                        f" Maximum age is {max_age_seconds} seconds."
                    )
                logger.info(f"Image age: {age.total_seconds():.1f} seconds")
            else:
                logger.warning("No Last-Modified header found, skipping age check")

        # Get the actual image data
        async with session.get(url) as response:
            response.raise_for_status()
            return await response.content.read()


class _SplitMinio:
    """拍照亭改造：上傳用內部連線，產生下載連結用公開網址的簽章。"""

    def __init__(self, uploader: Minio, signer: Minio):
        self.uploader = uploader
        self.signer = signer

    def put_object(self, *args, **kwargs):
        return self.uploader.put_object(*args, **kwargs)

    def presigned_get_object(self, *args, **kwargs):
        return self.signer.presigned_get_object(*args, **kwargs)


def _create_external_sharing_urls(
    external_minio: Minio,
    bucket: str,
    image_bytes: bytes,
    object_key: str,
    expires: timedelta,
    through_html: bool,
) -> tuple[str | None, str | None]:
    """
    Upload image to external MinIO and create sharing URLs.
    """
    logger.debug(
        f"Creating external sharing URLs: bucket={bucket}, "
        f"object_key={object_key}, image_size={len(image_bytes)} bytes, "
        f"expires={expires}, through_html={through_html}"
    )

    try:
        logger.debug(f"Uploading image to external MinIO: {object_key}")
        external_minio.put_object(
            bucket,
            object_key,
            io.BytesIO(image_bytes),
            length=len(image_bytes),
            content_type="image/png",
        )
        logger.debug(f"Successfully uploaded image to external MinIO: {object_key}")

        image_download_url = external_minio.presigned_get_object(
            bucket,
            object_key,
            expires=expires,
        )
        logger.debug(f"Generated presigned URL (length: {len(image_download_url)})")
    except Exception:
        logger.exception("Failed to upload image to external MinIO")
        return None, None

    # Optionally create HTML download page
    download_page_url = None
    if through_html:
        logger.debug("Generating HTML download page")
        download_page_html = _generate_download_page_html(image_download_url)
        download_page_html_bytes = download_page_html.encode("utf-8")
        download_page_storage_key = f"html/download_page_{uuid.uuid4()}.html"
        logger.debug(
            f"HTML page size: {len(download_page_html_bytes)} bytes, "
            f"storage_key: {download_page_storage_key}"
        )

        try:
            logger.debug(
                f"Uploading HTML page to external MinIO: {download_page_storage_key}"
            )
            external_minio.put_object(
                bucket,
                download_page_storage_key,
                io.BytesIO(download_page_html_bytes),
                length=len(download_page_html_bytes),
                content_type="text/html",
            )
            logger.debug(
                f"Successfully uploaded HTML page: {download_page_storage_key}"
            )

            download_page_url = external_minio.presigned_get_object(
                bucket,
                download_page_storage_key,
                expires=expires,
                response_headers={
                    "response-content-type": "text/html",
                    "response-content-disposition": "inline",
                },
            )
            logger.debug(
                f"Generated presigned URL for HTML page "
                f"(length: {len(download_page_url)})"
            )
        except (S3Error, MaxRetryError, ConnectionError, OSError):
            logger.exception("Failed to upload HTML page to external MinIO")

    # Return QR target (HTML page or direct image) and download page URL
    qr_target_url = download_page_url or image_download_url
    return qr_target_url, download_page_url


def _generate_download_page_html(image_download_url: str) -> str:
    return f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <style>
                * {{
                    margin: 0;
                    padding: 0;
                    box-sizing: border-box;
                }}

                body {{
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
                    background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                    min-height: 100vh;
                    display: flex;
                    flex-direction: column;
                    align-items: center;
                    justify-content: center;
                    padding: 20px;
                }}

                .container {{
                    max-width: 500px;
                    width: 100%;
                    background: white;
                    border-radius: 20px;
                    overflow: hidden;
                    box-shadow: 0 20px 60px rgba(0,0,0,0.3);
                }}

                .image-container {{
                    width: 100%;
                    background: #f8f9fa;
                    display: flex;
                    align-items: center;
                    justify-content: center;
                    padding: 30px;
                }}

                .image-container img {{
                    max-width: 100%;
                    height: auto;
                    border-radius: 12px;
                    box-shadow: 0 4px 12px rgba(0,0,0,0.1);
                }}

                .actions {{
                    padding: 20px;
                    background: white;
                }}

                .button {{
                    width: 100%;
                    padding: 16px;
                    margin-bottom: 12px;
                    border: none;
                    border-radius: 12px;
                    font-size: 17px;
                    font-weight: 600;
                    cursor: pointer;
                    display: flex;
                    align-items: center;
                    justify-content: center;
                    gap: 10px;
                    transition: all 0.2s ease;
                    text-decoration: none;
                    color: white;
                }}

                .button:active {{
                    transform: scale(0.98);
                }}

                .button-share {{
                    background: #007AFF;
                }}

                .button-share:hover {{
                    background: #0051D5;
                }}

                .button-exit {{
                    background: #FF3B30;
                    margin-bottom: 0;
                }}

                .button-exit:hover {{
                    background: #D62E24;
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="image-container">
                    <img src="{image_download_url}" alt="Generated Image" id="image" />
                </div>
                <div class="actions">
                    <button class="button button-share" onclick="shareImage()">
                        Share
                    </button>
                    <button class="button button-exit" onclick="closeWindow()">
                        Exit
                    </button>
                </div>
            </div>

            <script>
                async function shareImage() {{
                    const imageUrl = "{image_download_url}";

                    // Check if Web Share API is supported
                    if (navigator.share) {{
                        try {{
                            // Fetch the image as blob
                            const response = await fetch(imageUrl);
                            const blob = await response.blob();
                            const file = new File([blob], 'image.png', {{ type: blob.type }});

                            await navigator.share({{
                                title: 'Check out this image!',
                                text: 'Check out this image I generated with Spark & Reachy Photo Booth!',
                                files: [file]
                            }});
                        }} catch (error) {{
                            // Fallback to sharing just the URL
                            try {{
                                await navigator.share({{
                                    title: 'Check out this image!',
                                    text: 'Check out this image I generated with Spark & Reachy Photo Booth!',
                                    url: imageUrl
                                }});
                            }} catch (err) {{
                                window.open("{image_download_url}", "_blank");
                            }}
                        }}
                    }} else {{
                        window.open("{image_download_url}", "_blank");
                    }}
                }}


                function closeWindow() {{
                    // Try to close the window/tab
                    if (window.opener) {{
                        window.close();
                    }} else {{
                        // If can't close, navigate back or show message
                        if (window.history.length > 1) {{
                            window.history.back();
                        }} else {{
                            alert('You can now close this tab');
                        }}
                    }}
                }}
            </script>
        </body>
        </html>
        """  # noqa: E501


async def _stylize_with_style_api(config, image_data: bytes, style: str, prompt: str) -> bytes:
    """Call the custom style-transfer API (POST /v1/stylize) and return PNG bytes."""
    base = config.style_api_url.rstrip("/")
    headers = {"Authorization": f"Bearer {config.style_api_key}"}
    timeout = aiohttp.ClientTimeout(total=config.style_api_timeout)
    styles_to_try = [style or config.style_api_default_style]
    if styles_to_try[0] != config.style_api_default_style:
        styles_to_try.append(config.style_api_default_style)
    last_error = ""
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for style_id in styles_to_try:
            form = aiohttp.FormData()
            form.add_field("image", image_data, filename="photo.jpg", content_type="image/jpeg")
            form.add_field("style", style_id)
            form.add_field("extra_prompt", (prompt or "")[:300])
            logger.info(f"Calling style API: style={style_id}, prompt='{(prompt or '')[:60]}'")
            async with session.post(f"{base}/v1/stylize", data=form, headers=headers) as response:
                if response.status == 200:
                    return await response.read()
                last_error = f"HTTP {response.status}: {(await response.text())[:300]}"
                logger.warning(f"Style API failed with style={style_id}: {last_error}")
                if response.status != 400:
                    break
    raise RuntimeError(f"Style API failed: {last_error}")


@register_function(config_type=GenerateImageToolConfig)
async def generate_image_tool(config: GenerateImageToolConfig, _: Builder):
    # Initialize MinIO clients
    logger.debug(
        f"Initializing internal MinIO: url={config.internal_minio.base_url}, "
        f"bucket={config.internal_minio.bucket}, secure={config.internal_minio.secure}"
    )
    try:
        internal_minio = initialize_minio(
            config.internal_minio.base_url,
            config.internal_minio.access_key,
            config.internal_minio.secret_key.get_secret_value(),
            config.internal_minio.bucket,
            policy=POLICY_TEMPLATE.format(bucket=config.internal_minio.bucket),
            secure=config.internal_minio.secure,
            create_bucket=config.internal_minio.create_bucket,
            timeout=config.internal_minio.timeout,
            num_retries=config.internal_minio.num_retries,
            backoff_factor=config.internal_minio.backoff_factor,
        )
        logger.debug("Successfully initialized internal MinIO")
    except Exception:
        logger.exception("Failed to initialize MinIO")
        raise

    logger.debug(
        f"Initializing external MinIO: url={config.external_minio.base_url}, "
        f"bucket={config.external_minio.bucket}, secure={config.external_minio.secure}"
    )
    # 拍照亭改造：QR code 的公開網址（例如 Cloudflare 通道）跟內部的 MinIO 是同一台。
    # 原版在啟動時就透過公開網址連線檢查，通道剛開、還連不到時就會失敗，
    # 整場都沒有 QR code。改成：上傳走內部連線，只用公開網址在本機產生簽章連結，
    # 不需要連網，也不怕通道比 agent 晚就緒。
    try:
        signer = Minio(
            config.external_minio.base_url,
            access_key=config.external_minio.access_key,
            secret_key=config.external_minio.secret_key.get_secret_value(),
            secure=config.external_minio.secure,
            region="us-east-1",  # 指定 region，產生連結時就不會去連網查詢
        )
        if config.external_minio.bucket != config.internal_minio.bucket:
            if not internal_minio.bucket_exists(config.external_minio.bucket):
                internal_minio.make_bucket(config.external_minio.bucket)
        external_minio = _SplitMinio(uploader=internal_minio, signer=signer)
        logger.info(
            f"QR code links will use {config.external_minio.base_url} "
            "(upload via internal MinIO)"
        )
    except Exception:
        logger.exception(
            "Failed to set up QR code sharing. Image sharing will not be available"
        )
        external_minio = None

    async def _inner(input: GenerateImageInput) -> GenerateImageOutput:
        logger.debug(
            f"generate_image_tool called: action_uuid={input.action_uuid}, "
            f"prompt='{input.prompt[:50]}...', image_url={input.image_url_or_path}"
        )

        if not input.image_url_or_path:
            raise InvalidImageError("image_url_or_path is required")

        logger.info(f"Reading image from URL: {input.image_url_or_path}")

        image_data = await _fetch_and_validate_image(
            input.image_url_or_path, config.max_image_age
        )

        if not image_data:
            raise InvalidImageError("Failed to get image data")

        logger.debug(f"Fetched and validated input image: {len(image_data)} bytes")
        if config.style_api_url:
            image_bytes = await _stylize_with_style_api(
                config, image_data, input.style, input.prompt
            )
        else:
            image_base64_str = base64.b64encode(image_data).decode("utf-8")
            request_data = {
                "prompt": input.prompt,
                "image": f"data:image/png;base64,{image_base64_str}",
                "steps": config.steps,
                "disable_safety_checker": config.disable_safety_checker,
            }
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    config.base_url,
                    json=request_data,
                    headers={"Content-Type": "application/json"},
                ) as response,
            ):
                response.raise_for_status()
                result = await response.json()
            image_bytes = base64.b64decode(result["artifacts"][0]["base64"])
        logger.debug(f"Decoded generated image: {len(image_bytes)} bytes")

        image_object_key = _upload_to_minio(
            internal_minio,
            config.internal_minio.bucket,
            f"images/generated_{input.action_uuid}.jpg",
            image_bytes,
            "image/jpeg",
        )
        if not image_object_key:
            raise RuntimeError("Failed to upload image to internal MinIO")
        internal_url = f"http://{config.internal_minio.base_url}/{config.internal_minio.bucket}/{image_object_key}"
        logger.debug(f"Image uploaded to internal MinIO: {internal_url}")

        if not external_minio:
            logger.debug("External MinIO not available, skipping QR code generation")
            return GenerateImageOutput(
                image_url=internal_url,
                description=f"The generated image of `{input.prompt}`."
                " The QR code is not available.",
                qrcode_url=None,
            )

        # Create external sharing URLs
        logger.debug("Creating external sharing URLs for QR code")
        qr_target_url, _ = _create_external_sharing_urls(
            external_minio,
            config.external_minio.bucket,
            image_bytes,
            image_object_key,
            _parse_duration(config.qrcode_expires),
            config.through_html,
        )

        # If external upload failed, return without QR code
        if not qr_target_url:
            logger.warning(
                "Failed to create external sharing URLs, QR code unavailable"
            )
            return GenerateImageOutput(
                image_url=internal_url,
                description=f"The generated image of `{input.prompt}`."
                " The QR code is not available.",
                qrcode_url=None,
            )

        logger.debug(f"QR target URL created: {qr_target_url[:100]}...")
        qrcode_bytes = _generate_qr_code(qr_target_url)

        logger.debug("Uploading QR code to internal MinIO")
        qrcode_object_key = _upload_to_minio(
            internal_minio,
            config.internal_minio.bucket,
            f"qrcode/qrcode_{uuid.uuid4()}.png",
            qrcode_bytes,
            "image/png",
        )

        qrcode_url = (
            f"http://{config.internal_minio.base_url}/{config.internal_minio.bucket}/{qrcode_object_key}"
            if qrcode_object_key
            else None
        )

        if qrcode_url:
            logger.debug(f"QR code uploaded successfully: {qrcode_url}")
        else:
            logger.warning("Failed to upload QR code to internal MinIO")

        return GenerateImageOutput(
            image_url=internal_url,
            description=f"The generated image of `{input.prompt}`.",
            qrcode_url=qrcode_url,
        )

    style_list_text = ""
    if config.style_api_url:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
                async with session.get(f"{config.style_api_url.rstrip('/')}/v1/styles") as r:
                    r.raise_for_status()
                    styles = (await r.json())["styles"]
            style_list_text = (
                "\nAvailable styles (pass the id in `style`): "
                + ", ".join(f"{x['id']} ({x['name']})" for x in styles)
                + f". Default: {config.style_api_default_style}."
                " Put any extra wishes, in English, in `prompt`."
            )
            logger.info(f"Loaded {len(styles)} styles from style API")
        except Exception:
            logger.exception("Failed to load style list from style API")
            style_list_text = f"\nPass a style id in `style` (default: {config.style_api_default_style})."

    yield FunctionInfo.create(
        single_fn=_inner,
        input_schema=GenerateImageInput,
        single_output_schema=GenerateImageOutput,
        description=f"""
Generate an image given a prompt and an image.
The image must not be older than {config.max_image_age} seconds.{style_list_text}
""",
    )
