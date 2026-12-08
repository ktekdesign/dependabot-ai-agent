"""Envio de email via SMTP (Gmail com senha de app, AWS SES, Hostinger etc.).

Teste só o email, com o diálogo SMTP na tela:
    python3 main.py test-email
"""

import smtplib
import ssl
from email.message import EmailMessage

from dependabot_fixer.config import Settings, load_settings


def _ssl_context() -> ssl.SSLContext:
    """Usa o pacote de CAs do certifi: o Python do python.org no macOS não lê os do sistema."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def send_email(s: Settings, subject: str, body: str, debug: bool = False) -> None:
    if not (s.smtp_host and s.email_to and s.email_from):
        raise RuntimeError("SMTP não configurado (SMTP_HOST, EMAIL_FROM/SMTP_USER, EMAIL_TO)")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = s.email_from
    msg["To"] = s.email_to
    msg.set_content(body)

    where = f"{s.smtp_host}:{s.smtp_port} ({'SSL' if s.smtp_port == 465 else 'STARTTLS'})"
    ctx = _ssl_context()
    stage = "conexão"
    try:
        if s.smtp_port == 465:
            smtp = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=30, context=ctx)
        else:
            smtp = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30)
        with smtp:
            smtp.set_debuglevel(1 if debug else 0)
            if s.smtp_port != 465:
                smtp.ehlo()
                smtp.starttls(context=ctx)
                smtp.ehlo()
            if s.smtp_user:
                stage = "login"
                # Nunca exibir o diálogo de login: AUTH PLAIN/LOGIN é só base64 da senha.
                smtp.set_debuglevel(0)
                smtp.login(s.smtp_user, s.smtp_password or "")
                smtp.set_debuglevel(1 if debug else 0)
            stage = "envio"
            smtp.send_message(msg)
    except smtplib.SMTPServerDisconnected as e:
        if stage == "login":
            # O Gmail fecha a conexão depois de recusar a senha, escondendo o erro 535.
            raise RuntimeError(
                f"Login SMTP recusado em {where} para {s.smtp_user}. "
                "No Gmail, use uma senha de app (não a senha normal)."
            ) from e
        raise RuntimeError(f"Falha SMTP em {where} na etapa {stage}: {e}") from e
    except smtplib.SMTPAuthenticationError as e:
        raise RuntimeError(
            f"Login SMTP recusado em {where} para {s.smtp_user}: {e.smtp_error!r}. "
            "No Gmail, use uma senha de app (não a senha normal)."
        ) from e
    except (smtplib.SMTPException, OSError) as e:
        raise RuntimeError(f"Falha SMTP em {where}: {type(e).__name__}: {e}") from e


def test_email() -> int:
    """Manda um email de teste mostrando o diálogo SMTP (sem o login). Usado por `main.py test-email`."""
    s = load_settings()
    print(f"Enviando teste via {s.smtp_host}:{s.smtp_port} como {s.smtp_user} para {s.email_to}\n")
    try:
        send_email(s, "[Dependabot AI] Teste de email", "Se você recebeu isto, o SMTP está ok.",
                   debug=True)
    except RuntimeError as e:
        print(f"\nERRO: {e}")
        return 1
    print("\nOK: email enviado.")
    return 0
