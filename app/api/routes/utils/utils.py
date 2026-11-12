from fastapi import APIRouter, Depends, Request
from pydantic.networks import EmailStr

from app.utils import generate_test_email, send_email
from app.models.sample.model import SampleBase
from app.core.security import get_api_key
from app.core.logging import log_endpoint, log_business_event

router = APIRouter(prefix="/utils", tags=["utils"])

@router.post(
    "/test-email/",
    status_code=201,
    dependencies=[Depends(get_api_key)]
)
@log_endpoint(custom_data={"feature": "email_testing", "action": "send_test_email"})
async def test_email(email_to: EmailStr, request: Request) -> str:
    """
    Test emails.
    """
    # Log business event for audit trail
    log_business_event(
        "email_test_requested", 
        {"email_to": str(email_to), "user_action": "test_email"}, 
        request
    )
    
    email_data = await generate_test_email(email_to=email_to)
    await send_email(
        email_to=email_to,
        subject=email_data.subject,
        html_content=email_data.html_content,
    )
    
    # Log successful email send
    log_business_event(
        "email_test_sent_successfully", 
        {"email_to": str(email_to), "subject": email_data.subject}, 
        request
    )
    
    return "Test email sent"

@router.get("/health-check/")
@log_endpoint()
async def health_check(request: Request) -> bool:
    """Simple health check endpoint with logging"""
    return True

@router.get("/logging-debug", dependencies=[Depends(get_api_key)])
@log_endpoint(custom_data={"feature": "debugging", "action": "test_error_logging"})
async def trigger_error(request: Request):
    """Test endpoint to demonstrate error logging (replaces sentry-debug)"""
    log_business_event(
        "intentional_error_triggered", 
        {"reason": "testing_error_logging", "endpoint": "logging-debug"}, 
        request
    )
    division_by_zero = 1 / 0
    
@router.post("/sample-post", dependencies=[Depends(get_api_key)])
@log_endpoint(custom_data={"feature": "sample_data", "action": "create_sample", "data_type": "SampleBase"})
async def sample_post(data: SampleBase, request: Request) -> SampleBase:
    """Sample POST endpoint with comprehensive logging"""
    
    # Log the data processing event
    log_business_event(
        "sample_data_processing_started", 
        {
            "data_fields": list(data.model_dump().keys()),
            "processing_type": "sample_creation"
        }, 
        request
    )
    
    # from app.models.sample.crud import create_sample
    # from app.core.db import engine
    # from sqlmodel.ext.asyncio.session import AsyncSession
    # async with AsyncSession(engine) as session:
    #     data = await create_sample(db=session, sample=data)
    
    # Log successful processing
    log_business_event(
        "sample_data_processed_successfully", 
        {"result": "data_returned", "processing_duration": "immediate"}, 
        request
    )
    
    return data
@router.get("/my-first-endpoint",dependencies=[Depends(get_api_key)])
async def my_first_endpoint(request: Request) -> str:
    """A simple endpoint to demonstrate logging and API key security."""
    log_business_event(
        "my_first_endpoint_called", 
        {"endpoint": "/my-first-endpoint", "user_action": "called_endpoint"}, 
        request
    )
    return "Hello, this is my first endpoint!"