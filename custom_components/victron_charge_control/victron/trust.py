"""TLS trust for local GX connections."""

import asyncio
import hashlib
import logging
import ssl
from contextvars import ContextVar

import aiohttp
from victron_mqtt import AuthenticationError as AuthenticationError
from victron_mqtt import PairingError, request_pairing_token
from yarl import URL


class TrustError(ssl.SSLCertVerificationError):
    """The GX certificate could not be verified."""


def mqtt_context(pin: str | None) -> ssl.SSLContext:
    """Check the confirmed certificate on every Paho connection and reconnect."""
    if pin is None:
        return ssl.create_default_context()

    # Paho defers its handshake until after wrap_socket. Check the actual peer
    # here, before returning control to Paho to send the CONNECT credentials.
    class PinnedSocket(ssl.SSLSocket):
        def do_handshake(self, block=False):
            super().do_handshake(block)
            if hashlib.sha256(self.getpeercert(binary_form=True)).hexdigest() != pin:
                self.close()
                raise TrustError("GX MQTT certificate changed")

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.sslsocket_class = PinnedSocket
    return context


async def probe(host: str, port: int) -> tuple[str, bool]:
    """Return the SHA-256 leaf fingerprint and whether system trust verified it."""
    try:
        async with asyncio.timeout(10):
            context = await asyncio.to_thread(ssl.create_default_context)
            try:
                _, writer = await asyncio.open_connection(host, port, ssl=context)
                verified = True
            except ssl.SSLCertVerificationError as error:
                # Only a self-signed leaf may be presented for manual trust.
                if error.verify_code != 18:  # X509_V_ERR_DEPTH_ZERO_SELF_SIGNED_CERT
                    raise TrustError("GX certificate verification failed") from None
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                _, writer = await asyncio.open_connection(host, port, ssl=context)
                verified = False
            try:
                leaf = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
                return hashlib.sha256(leaf).hexdigest(), verified
            finally:
                writer.close()
                await writer.wait_closed()
    except TrustError:
        raise
    except OSError:
        raise ConnectionError("Could not reach GX") from None


# The pairing helper logs the token name and raw error responses. Suppress its
# records only for our request, leaving other integrations' logging untouched.
_pairing = ContextVar("gx_pairing", default=False)
logging.getLogger("victron_mqtt.pairing").addFilter(lambda record: not _pairing.get())


async def _reject_redirect(*args):
    raise TrustError("GX pairing redirect refused")


async def pair(
    host: str, device_id: str, pin: str | None, *, port: int = 443
) -> tuple[str, str]:
    """Pair only over the confirmed HTTPS connection."""
    authority = URL.build(host=host, port=port).authority
    trace = aiohttp.TraceConfig()
    trace.on_request_redirect.append(_reject_redirect)
    token = _pairing.set(True)
    try:
        verify = aiohttp.Fingerprint(bytes.fromhex(pin)) if pin is not None else True
        async with aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(ssl=verify),
            timeout=aiohttp.ClientTimeout(total=10),
            trace_configs=[trace],
        ) as session:
            result = await request_pairing_token(authority, device_id, session=session)
            credentials = result.token_name, result.password
            if all(isinstance(value, str) and value for value in credentials):
                return credentials
    except TrustError:
        raise
    except (aiohttp.ServerFingerprintMismatch, aiohttp.ClientConnectorCertificateError):
        raise TrustError("GX HTTPS certificate changed") from None
    except (PairingError, KeyError, ValueError, TypeError, AttributeError):
        # Avoid chaining an exception that includes the raw response.
        pass
    except (aiohttp.ClientError, OSError):
        raise ConnectionError("Could not reach GX") from None
    finally:
        _pairing.reset(token)
    raise AuthenticationError("GX pairing failed")
