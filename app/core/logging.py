import json
import logging
import time
import uuid
from datetime import datetime
from functools import wraps
from typing import Any, Dict, Optional, Union, Callable
import asyncio
from contextlib import asynccontextmanager

from fastapi import Request, Response, HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response as StarletteResponse
import traceback
from pydantic import BaseModel
from app.core.config import settings
# Configure structured logging for Azure App Services
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler()  # This outputs to console for Azure App Services
    ]
)

logger = logging.getLogger(f"{settings.PROJECT_NAME}_api")


class RequestLogData(BaseModel):
    """Model for request log data"""
    trace_id: str
    timestamp: str
    method: str
    url: str
    path: str
    query_params: Dict[str, Any]
    headers: Dict[str, str]
    client_ip: str
    user_agent: str
    referer: Optional[str] = None
    request_body: Optional[Union[Dict, str]] = None
    request_size: int
    route: Optional[str] = None


class ResponseLogData(BaseModel):
    """Model for response log data"""
    trace_id: str
    status_code: int
    response_headers: Dict[str, str]
    response_body: Optional[Union[Dict, str]] = None
    response_size: int
    duration_ms: float


class ErrorLogData(BaseModel):
    """Model for error log data"""
    trace_id: str
    error_type: str
    error_message: str
    stack_trace: str
    endpoint: Optional[str] = None
    timestamp: str


SENSITIVE_BODY_KEYS = {
    "password", "confirm", "confirm_password", "new_password", "old_password",
    "token", "access_token", "refresh_token", "authorization", "secret",
    "p256dh", "auth", "keys", "push_subscription", "subscription",
}


def redact(value: Any) -> Any:
    """Recursively mask sensitive keys so credentials never reach the logs."""
    if isinstance(value, dict):
        return {
            k: ("***REDACTED***" if str(k).lower() in SENSITIVE_BODY_KEYS else redact(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


class APILogger:
    """Comprehensive API logging service similar to Sentry"""
    
    def __init__(self, log_request_body: bool = True, log_response_body: bool = True, 
                 max_body_size: int = 10000, sensitive_headers: Optional[list] = None):
        self.log_request_body = log_request_body
        self.log_response_body = log_response_body
        self.max_body_size = max_body_size
        self.sensitive_headers = sensitive_headers or [
            'authorization', 'cookie', 'x-api-key', 'x-auth-token', 'set-cookie'
        ]
        self._active_requests = {}
    
    def _sanitize_headers(self, headers: Dict[str, str]) -> Dict[str, str]:
        """Remove or mask sensitive headers"""
        sanitized = {}
        for key, value in headers.items():
            if key.lower() in self.sensitive_headers:
                sanitized[key] = "***REDACTED***"
            else:
                sanitized[key] = value
        return sanitized
    
    def _get_client_ip(self, request: Request) -> str:
        """Extract client IP address from request, considering proxy headers"""
        # Check for forwarded headers (common in Azure App Services)
        forwarded_for = request.headers.get('x-forwarded-for')
        if forwarded_for:
            return forwarded_for.split(',')[0].strip()
        
        real_ip = request.headers.get('x-real-ip')
        if real_ip:
            return real_ip
        
        # Fallback to client host
        return request.client.host if request.client else "unknown"
    
    def _truncate_body(self, body: Any) -> Any:
        """Truncate body if it exceeds max size"""
        if isinstance(body, str) and len(body) > self.max_body_size:
            return body[:self.max_body_size] + "...[TRUNCATED]"
        elif isinstance(body, dict):
            body_str = json.dumps(body)
            if len(body_str) > self.max_body_size:
                return f"{body_str[:self.max_body_size]}...[TRUNCATED]"
        return body
    
    async def _get_request_body(self, request: Request) -> Optional[Union[Dict, str]]:
        """Safely extract request body"""
        if not self.log_request_body:
            return None
        
        try:
            # Check content type
            content_type = request.headers.get('content-type', '')
            
            if 'application/json' in content_type:
                body = await request.json()
                return self._truncate_body(redact(body))
            elif 'application/x-www-form-urlencoded' in content_type:
                form_data = await request.form()
                return redact(dict(form_data))
            elif 'multipart/form-data' in content_type:
                form_data = await request.form()
                # Don't log file contents, just metadata
                form_dict = {}
                for key, value in form_data.items():
                    if hasattr(value, 'filename'):  # File upload
                        form_dict[key] = f"<FILE: {value.filename}>"
                    else:
                        form_dict[key] = str(value)
                return redact(form_dict)
            else:
                # For other content types, get raw body
                body = await request.body()
                if body:
                    return self._truncate_body(body.decode('utf-8', errors='ignore'))
        except Exception as e:
            logger.warning(f"Failed to extract request body: {str(e)}")
            return f"<ERROR_EXTRACTING_BODY: {str(e)}>"
        
        return None
    
    def _get_response_body(self, response: StarletteResponse) -> Optional[Union[Dict, str]]:
        """Extract response body if possible"""
        if not self.log_response_body:
            return None
        
        try:
            # This is tricky with FastAPI responses, we'll handle this in middleware
            return None
        except Exception:
            return None
    
    def create_request_log(self, request: Request, trace_id: str, request_body: Optional[Union[Dict, str]] = None) -> RequestLogData:
        """Create structured request log data"""
        return RequestLogData(
            trace_id=trace_id,
            timestamp=datetime.utcnow().isoformat(),
            method=request.method,
            url=str(request.url),
            path=request.url.path,
            query_params=dict(request.query_params),
            headers=self._sanitize_headers(dict(request.headers)),
            client_ip=self._get_client_ip(request),
            user_agent=request.headers.get('user-agent', 'unknown'),
            referer=request.headers.get('referer'),
            request_body=request_body,
            request_size=len(str(request_body)) if request_body else 0,
            route=request.url.path
        )
    
    def create_response_log(self, trace_id: str, response: StarletteResponse, 
                           duration_ms: float, response_body: Optional[Union[Dict, str]] = None) -> ResponseLogData:
        """Create structured response log data"""
        return ResponseLogData(
            trace_id=trace_id,
            status_code=response.status_code,
            response_headers=self._sanitize_headers(dict(response.headers)),
            response_body=self._truncate_body(response_body) if response_body else None,
            response_size=len(str(response_body)) if response_body else 0,
            duration_ms=duration_ms
        )
    
    def create_error_log(self, trace_id: str, error: Exception, endpoint: Optional[str] = None) -> ErrorLogData:
        """Create structured error log data"""
        return ErrorLogData(
            trace_id=trace_id,
            error_type=type(error).__name__,
            error_message=str(error),
            stack_trace=traceback.format_exc(),
            endpoint=endpoint,
            timestamp=datetime.utcnow().isoformat()
        )
    
    def log_request(self, request_data: RequestLogData) -> None:
        """Log request data in structured format"""
        log_entry = {
            "event": "http_request",
            "trace_id": request_data.trace_id,
            "timestamp": request_data.timestamp,
            "level": "INFO",
            "request": {
                "method": request_data.method,
                "url": request_data.url,
                "path": request_data.path,
                "query_params": request_data.query_params,
                "client_ip": request_data.client_ip,
                "user_agent": request_data.user_agent,
                "referer": request_data.referer,
                "body": request_data.request_body,
                "size_bytes": request_data.request_size,
                "route": request_data.route
            }
        }
        
        logger.info(json.dumps(log_entry, ensure_ascii=False, indent=2))
    
    def log_response(self, response_data: ResponseLogData) -> None:
        """Log response data in structured format"""
        log_entry = {
            "event": "http_response",
            "trace_id": response_data.trace_id,
            "timestamp": datetime.utcnow().isoformat(),
            "level": "INFO",
            "response": {
                "status_code": response_data.status_code,
                "body": response_data.response_body,
                "size_bytes": response_data.response_size,
                "duration_ms": response_data.duration_ms
            }
        }
        
        logger.info(json.dumps(log_entry, ensure_ascii=False, indent=2))
    
    def log_error(self, error_data: ErrorLogData) -> None:
        """Log error data in structured format"""
        log_entry = {
            "event": "http_error",
            "trace_id": error_data.trace_id,
            "timestamp": error_data.timestamp,
            "level": "ERROR",
            "error": {
                "type": error_data.error_type,
                "message": error_data.error_message,
                "stack_trace": error_data.stack_trace,
                "endpoint": error_data.endpoint
            }
        }
        
        logger.error(json.dumps(log_entry, ensure_ascii=False, indent=2))
    
    def log_custom_event(self, event_name: str, data: Dict[str, Any], trace_id: Optional[str] = None) -> None:
        """Log custom events"""
        log_entry = {
            "event": event_name,
            "trace_id": trace_id or str(uuid.uuid4()),
            "timestamp": datetime.utcnow().isoformat(),
            "level": "INFO",
            "data": data
        }
        
        logger.info(json.dumps(log_entry, ensure_ascii=False, indent=2))


# Global logger instance
api_logger = APILogger()


class LoggingMiddleware(BaseHTTPMiddleware):
    """Middleware to automatically log all HTTP requests and responses"""
    
    def __init__(self, app, logger_instance: APILogger = None):
        super().__init__(app)
        self.api_logger = logger_instance or api_logger
    
    async def dispatch(self, request: Request, call_next) -> StarletteResponse:
        # Generate unique trace ID for this request
        trace_id = str(uuid.uuid4())
        
        # Add trace ID to request state for use in endpoints
        request.state.trace_id = trace_id
        
        start_time = time.time()
        
        # Log request
        try:
            # We need to read the body carefully to not consume it
            body_bytes = await request.body()
            
            # Create a new request with the body for the actual handler
            from starlette.requests import Request as StarletteRequest
            
            # Reconstruct the request with the body
            request._body = body_bytes
            
            # Extract request body for logging
            request_body = None
            if self.api_logger.log_request_body and body_bytes:
                try:
                    content_type = request.headers.get('content-type', '')
                    if 'application/json' in content_type:
                        request_body = json.loads(body_bytes.decode())
                    else:
                        request_body = body_bytes.decode('utf-8', errors='ignore')
                        if len(request_body) > self.api_logger.max_body_size:
                            request_body = request_body[:self.api_logger.max_body_size] + "...[TRUNCATED]"
                except Exception:
                    request_body = "<BODY_PARSE_ERROR>"
            
            request_log = self.api_logger.create_request_log(request, trace_id, request_body)
            self.api_logger.log_request(request_log)
            
        except Exception as e:
            logger.warning(f"Failed to log request: {str(e)}")
        
        # Process the request
        try:
            response = await call_next(request)
            duration_ms = (time.time() - start_time) * 1000
            
            # Log successful response
            try:
                response_log = self.api_logger.create_response_log(trace_id, response, duration_ms)
                self.api_logger.log_response(response_log)
            except Exception as e:
                logger.warning(f"Failed to log response: {str(e)}")
                
            return response
            
        except Exception as e:
            # Log error
            try:
                error_log = self.api_logger.create_error_log(trace_id, e, request.url.path)
                self.api_logger.log_error(error_log)
            except Exception as log_error:
                logger.error(f"Failed to log error: {str(log_error)}")
            
            # Re-raise the original exception
            raise e


def log_endpoint(
    log_request: bool = True,
    log_response: bool = True,
    log_errors: bool = True,
    custom_data: Optional[Dict[str, Any]] = None
):
    """
    Decorator to log API endpoint calls with detailed information
    
    Args:
        log_request: Whether to log request details
        log_response: Whether to log response details  
        log_errors: Whether to log errors
        custom_data: Additional custom data to include in logs
    """
    def decorator(func: Callable) -> Callable:
        if asyncio.iscoroutinefunction(func):
            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                request = None
                trace_id = str(uuid.uuid4())
                
                # Try to find the Request object in arguments
                for arg in args:
                    if isinstance(arg, Request):
                        request = arg
                        trace_id = getattr(request.state, 'trace_id', trace_id)
                        break
                
                # Check kwargs for request
                if not request and 'request' in kwargs:
                    request = kwargs['request']
                    trace_id = getattr(request.state, 'trace_id', trace_id)
                
                endpoint_name = f"{func.__module__}.{func.__name__}"
                start_time = time.time()
                
                try:
                    # Log custom endpoint entry if specified
                    if custom_data:
                        api_logger.log_custom_event(
                            f"endpoint_entry_{func.__name__}",
                            {**custom_data, "endpoint": endpoint_name},
                            trace_id
                        )
                    
                    result = await func(*args, **kwargs)
                    
                    # Log custom endpoint success if specified
                    if custom_data:
                        duration_ms = (time.time() - start_time) * 1000
                        api_logger.log_custom_event(
                            f"endpoint_success_{func.__name__}",
                            {**custom_data, "endpoint": endpoint_name, "duration_ms": duration_ms},
                            trace_id
                        )
                    
                    return result
                    
                except Exception as e:
                    if log_errors:
                        error_log = api_logger.create_error_log(trace_id, e, endpoint_name)
                        api_logger.log_error(error_log)
                    
                    if custom_data:
                        duration_ms = (time.time() - start_time) * 1000
                        api_logger.log_custom_event(
                            f"endpoint_error_{func.__name__}",
                            {
                                **custom_data, 
                                "endpoint": endpoint_name, 
                                "duration_ms": duration_ms,
                                "error": str(e)
                            },
                            trace_id
                        )
                    
                    raise e
            
            return async_wrapper
        
        else:
            @wraps(func)
            def sync_wrapper(*args, **kwargs):
                request = None
                trace_id = str(uuid.uuid4())
                
                # Try to find the Request object in arguments
                for arg in args:
                    if isinstance(arg, Request):
                        request = arg
                        trace_id = getattr(request.state, 'trace_id', trace_id)
                        break
                
                endpoint_name = f"{func.__module__}.{func.__name__}"
                start_time = time.time()
                
                try:
                    if custom_data:
                        api_logger.log_custom_event(
                            f"endpoint_entry_{func.__name__}",
                            {**custom_data, "endpoint": endpoint_name},
                            trace_id
                        )
                    
                    result = func(*args, **kwargs)
                    
                    if custom_data:
                        duration_ms = (time.time() - start_time) * 1000
                        api_logger.log_custom_event(
                            f"endpoint_success_{func.__name__}",
                            {**custom_data, "endpoint": endpoint_name, "duration_ms": duration_ms},
                            trace_id
                        )
                    
                    return result
                    
                except Exception as e:
                    if log_errors:
                        error_log = api_logger.create_error_log(trace_id, e, endpoint_name)
                        api_logger.log_error(error_log)
                    
                    if custom_data:
                        duration_ms = (time.time() - start_time) * 1000
                        api_logger.log_custom_event(
                            f"endpoint_error_{func.__name__}",
                            {
                                **custom_data,
                                "endpoint": endpoint_name, 
                                "duration_ms": duration_ms,
                                "error": str(e)
                            },
                            trace_id
                        )
                    
                    raise e
            
            return sync_wrapper
    
    return decorator


def get_trace_id(request: Request) -> str:
    """Utility function to get trace ID from request"""
    return getattr(request.state, 'trace_id', str(uuid.uuid4()))


def log_business_event(event_name: str, data: Dict[str, Any], request: Optional[Request] = None):
    """Log custom business events with optional request context"""
    trace_id = get_trace_id(request) if request else str(uuid.uuid4())
    api_logger.log_custom_event(event_name, data, trace_id)
