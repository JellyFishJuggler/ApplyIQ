from fastapi import FastAPI, Depends, HTTPException, Response, Request, UploadFile, File
from fastapi.responses import FileResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from pwdlib import PasswordHash

from chatbot.database import sessionMaker, engine
import chatbot.model
from sqlalchemy.orm import Session
from chatbot.model import User, ChatThread  
from chatbot.llm_model import _responseChatBot, getHistory, extract_text
from src.chatbot.memory import extract_and_save_memory
from src.chatbot.llm.rag import ingest_text

from chatbot.llm_model import delete_user_checkpoints as chat_db
from chatbot.llm.tools import delete_user_jobs as tool_db
from chatbot.llm.rag import delete_user_docs as rag_db
from chatbot.memory import delete_user_memories as memory_db
from .config import IS_PRODUCTION

from pathlib import Path
from uuid import uuid4
import jwt
from datetime import datetime, timezone, timedelta

from dotenv import load_dotenv
import os

import random

import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from io import BytesIO
from pypdf import PdfReader

load_dotenv()
app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5500", "http://localhost:5500"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

INDEX_HTML = Path(__file__).with_name("index.html")

#python -c "import secrets; print(secrets.token_hex(32))"
SECRET_KEY = os.getenv('JWT_SECRET_KEY') or os.getenv('SECRET_KEY')
if not SECRET_KEY:
    raise RuntimeError("JWT_SECRET_KEY must be set to sign access tokens")
ALGORITHM = 'HS256'

security = HTTPBearer()

pwd_hash = PasswordHash.recommended()

chatbot.model.Base.metadata.create_all(bind=engine)


def get_current_user(request: Request):

    token = request.cookies.get('access_token')

    if not token:
        raise HTTPException(status_code=401, detail='Not Authorized')

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username : str = payload.get('sub')
        if username is None:
            raise HTTPException(status_code=401, detail='Invalid authentication credentials')
        return username
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail='Could not validate crednetials')


def create_access_token(data: dict):

    to_encode = data.copy()
    exp_time = datetime.now(timezone.utc) + timedelta(minutes=10)
    to_encode.update({"exp":exp_time})

    encode_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encode_jwt


def get_db():
    db = sessionMaker()
    
    try:
        yield db
    finally:
        db.close()

def send_otp_email(receiver_email: str, otp: str):
    sender_email = os.getenv('SMTP_EMAIL')
    sender_password = os.getenv('SMTP_PASSWORD')
    smtp_server = os.getenv('SMTP_SERVER', 'smtp.gmail.com')
    try:
        port = int(os.getenv('SMTP_PORT', '587'))
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="SMTP_PORT must be a number.") from exc

    if not sender_email or not sender_password:
        raise HTTPException(
            status_code=500,
            detail="SMTP_EMAIL and SMTP_PASSWORD must be configured."
        )

    message = MIMEMultipart("alternative")
    message["Subject"] = "Your AI Chat Platform Verification Code"
    message["From"] = sender_email
    message["To"] = receiver_email

    text = f"Your verification code is: {otp}"
    html = f"""
    <div style="font-family: Arial, sans-serif; padding: 20px; background-color: #f4f4f4; border-radius: 8px;">
        <h2 style="color: #bb86fc;">Account Verification</h2>
        <p>Thank you for signing up! Use the verification code below to activate your account:</p>
        <div style="font-size: 24px; font-weight: bold; background: #fff; padding: 10px; width: fit-content; border-radius: 4px; letter-spacing: 4px; color: #333;">
            {otp}
        </div>
        <p style="color: #666; font-size: 12px; margin-top: 20px;">If you didn't request this, you can safely ignore this email.</p>
    </div>
    """

    message.attach(MIMEText(text, 'plain'))
    message.attach(MIMEText(html, 'html'))

    try:
        with smtplib.SMTP(smtp_server, port) as server:
            server.starttls()
            server.login(sender_email, sender_password)
            server.sendmail(sender_email, receiver_email, message.as_string())
        print(f"--- [EMAIL SUCCESS] OTP successfully sent to {receiver_email} ---")

    except (OSError, smtplib.SMTPException) as e:
        print(f"--- [EMAIL ERROR] Failed to send email: {e} ---")
        raise HTTPException(
            status_code=500,
            detail="Failed to send OTP email. Check the SMTP host, port, TLS, and credentials."
        ) from e

class Signup(BaseModel):
    username: str
    password: str
    mail: str

class Login(BaseModel):
    username:str
    password:str

class Chat(BaseModel):
    message: str
    thread_id: str

class VerifyOTP(BaseModel):
    username:str
    otp:str

@app.get('/', include_in_schema=False)
def serve_ui():
    return FileResponse(INDEX_HTML)


@app.get('/health', include_in_schema=False)
def health():
    return {"api_status" : "live"}

@app.get('/me')
def current_session(currentUser: str = Depends(get_current_user)):
    return {"username": currentUser}

@app.post('/login') 
def login(credentials: Login, response: Response, database: Session = Depends(get_db)):

    user = database.query(User).filter(credentials.username == User.username).first()
    if not user:
        return {"error" : "No such user exists.", "login" : "failed"}

    if not user.is_verified:
        return {"error" : "Please verify your account first."}

    if not pwd_hash.verify(credentials.password, user.password):
        return {"error" : "Wrong password. Login Failed. Try again."}
    
    encoded_token = create_access_token(data={'sub':user.username})

    response.set_cookie(
        key='access_token',
        value=encoded_token,
        httponly=True,
        secure=IS_PRODUCTION,
        samesite='lax',
        max_age=600
    )
    
    return {"login" : "success", "username" : user.username, "access_token" : encoded_token, "token_type" : "bearer"}


@app.post('/logout')
def logout(response: Response):
    response.delete_cookie(
        key='access_token',
        httponly=True,
        secure=IS_PRODUCTION,
        samesite='lax'
    )
    return {"logout": "success"}

@app.post('/signup')
def signup(credentials: Signup, database: Session = Depends(get_db)):

    existing_user = database.query(User).filter(credentials.username == User.username).first()
    if existing_user:
        if (
            not existing_user.is_verified
            and existing_user.mail == credentials.mail
            and pwd_hash.verify(credentials.password, existing_user.password)
        ):
            previousOTP = existing_user.otp
            generatedOTP = str(random.randint(1000,9999))
            existing_user.otp = generatedOTP
            database.commit()
            try:
                send_otp_email(existing_user.mail, generatedOTP)
            except Exception:
                existing_user.otp = previousOTP
                database.commit()
                raise
            return {"signin": "success"}
        return {"error" : "Username taken"}

    existing_mail = database.query(User).filter(credentials.mail == User.mail).first()
    if existing_mail:
        return {"error" : "Account exists with this mail."}

    generatedOTP = str(random.randint(1000,9999))

    newUser = User(
        username = credentials.username,
        password = pwd_hash.hash(credentials.password),
        mail = credentials.mail,
        otp=generatedOTP,
        is_verified=False
    )

    database.add(newUser)
    database.commit()
    try:
        send_otp_email(credentials.mail, generatedOTP)
    except Exception:
        database.delete(newUser)
        database.commit()
        raise

    return {"signin" : "success"}


@app.post('/verify-otp')
def verify_otp(credentials: VerifyOTP, response: Response, database: Session = Depends(get_db)):

    user = database.query(User).filter(credentials.username == User.username).first()
    if not user:
        return {"error"  : "User not found."}

    if user.otp != credentials.otp:
        return {"otp_status" : "Invalid OTP"}


    user.is_verified = True
    user.otp = ""
    database.commit()

    encoded_token = create_access_token(data={'sub': user.username})
    response.set_cookie(
        key='access_token',
        value=encoded_token,
        httponly=True,
        secure=IS_PRODUCTION,
        samesite='lax',
        max_age=600
    )

    return {
        "verification": "success",
        "message": "Account verified successfully.",
        "username": user.username
    }

@app.post('/chat')
def chat(credentials: Chat, currentUser: str = Depends(get_current_user), database: Session = Depends(get_db)):

    userInput = credentials.message
    response = _responseChatBot(_humanMessage=userInput, user_id=currentUser, thread_id=credentials.thread_id)    
    thread = database.query(ChatThread).filter(ChatThread.thread_id == credentials.thread_id, ChatThread.user_id == currentUser).first()

    if thread:
        if thread.title == 'New Chat':
            thread.title = userInput[:40]
        thread.updated_at = datetime.now(timezone.utc)
    database.commit()

    return {
        "username" : currentUser,
        "thread_id": credentials.thread_id,
        "HumanMessage" : userInput,
        "AIMessage" : response
    }


@app.post('/upload')
async def upload(file:UploadFile = File(...), currentUser: str = Depends(get_current_user)):

    raw_bytes = await file.read()
    if file.filename.lower().endswith('.txt'):
        text = raw_bytes.decode('utf-8')
    elif file.filename.lower().endswith('.pdf'):
        reader = PdfReader(BytesIO(raw_bytes))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    else:
        raise HTTPException(status_code=404, detail="This file format is not supported.")

    ingest_text(text,currentUser,file.filename)
    extract_and_save_memory(currentUser, file.filename, text)
    return {
        "message" : f"{file.filename} uploaded successfully."
    }


@app.get('/history/{thread_id}')
def _getHistory(thread_id:str, currentuser:str = Depends(get_current_user)) -> dict:
    return {"history":getHistory(thread_id=thread_id)}

@app.post('/threads')
def _newChat(database: Session = Depends(get_db), currentUser : str = Depends(get_current_user)):

    new_thread = ChatThread(thread_id = str(uuid4()), user_id = currentUser, title='New Chat', updated_at = datetime.now(timezone.utc))
    database.add(new_thread)
    database.commit()
    database.refresh(new_thread)
    return new_thread

@app.get('/threads')
def _chatThread(database: Session = Depends(get_db), currentUser: str = Depends(get_current_user)):

    thread = database.query(ChatThread).filter(ChatThread.user_id == currentUser).order_by(ChatThread.updated_at.desc()).all()

    return {'thread':thread}

@app.delete("/user/{user_id}")
def _deleteUser(user_id:str, currentUser:str = Depends(get_current_user), database: Session = Depends(get_db)):

    if currentUser != user_id:
        raise HTTPException(status_code=403, detail="Not authorized to delete this account")

    thread = database.query(ChatThread).filter(ChatThread.user_id == user_id).all()
    thread_ids = [t.thread_id for t in thread]

    chat_db(thread_ids)
    memory_db(user_id)
    rag_db(user_id)
    tool_db(user_id)

    database.query(ChatThread).filter(ChatThread.user_id == user_id).delete()
    user = database.query(User).filter(User.username == user_id).first()
    if user:
        database.delete(user)
    database.commit()

    return {"message": f"User '{user_id}' and all associated data deleted."}