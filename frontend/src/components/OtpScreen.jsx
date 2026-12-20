import { useEffect, useState, useRef } from 'react';
import { verifyOtp } from '../api.js';

export default function OtpScreen({ username, onBack, onVerified }) {
  const [otp, setOtp] = useState(['', '', '', '']);
  const [message, setMessage] = useState('');
  const [pending, setPending] = useState(false);
  const otpBoxes = useRef(Array(4).fill(null));

  useEffect(() => {
    otpBoxes.current[0]?.focus();
  }, []);

  const handleOtpChange = (index, event) => {
    const digit = event.target.value.replace(/\D/g, '').slice(0, 1);
    setOtp((previous) => {
      const next = [...previous];
      next[index] = digit;
      return next;
    });
    if (digit && index < 3) otpBoxes.current[index + 1]?.focus();
  };

  const handleOtpKeyDown = (index, event) => {
    if (event.key === 'Backspace' && event.target.value === '') {
      const previous = index - 1;
      if (previous >= 0) otpBoxes.current[previous]?.focus();
    }
    if (event.key === 'ArrowLeft' && index > 0) {
      event.preventDefault();
      otpBoxes.current[index - 1]?.focus();
    }
    if (event.key === 'ArrowRight' && index < 3) {
      event.preventDefault();
      otpBoxes.current[index + 1]?.focus();
    }
  };

  const handleOtpPaste = (event) => {
    event.preventDefault();
    const digits = event.clipboardData.getData('text').replace(/\D/g, '').slice(0, 4);
    if (!digits) return;
    setOtp((previous) => {
      const next = [...previous];
      digits.split('').forEach((digit, digitIndex) => {
        next[digitIndex] = digit;
      });
      return next;
    });
    otpBoxes.current[Math.min(digits.length, 4) - 1]?.focus();
  };

  const handleVerify = async (event) => {
    event.preventDefault();
    const trimmedOtp = otp.join('');
    if (pending) return;

    if (!username) {
      setMessage('Account username is missing. Go back and try again.');
      return;
    }
    if (!/^\d{4}$/.test(trimmedOtp)) {
      setMessage('Enter the 4-digit OTP.');
      return;
    }

    try {
      setPending(true);
      const { ok, data } = await verifyOtp(username, trimmedOtp);
      if (ok && data.verification === 'success') {
        setOtp(['', '', '', '']);
        onVerified(username);
      } else {
        setMessage(data.otp_status || data.error || 'OTP verification failed.');
      }
    } catch {
      setMessage('Server error or connection failed.');
    } finally {
      setPending(false);
    }
  };

  return (
    <div className="container" id="otp-container">
      <div className="auth-card">
        <div className="auth-brand">ApplyIQ</div>
        <h2>Verify Your Account</h2>
      <p className="subtitle">
        Enter the 4-digit code sent to the email for{' '}
        <strong id="otp-username">{username}</strong>.
      </p>

      <form onSubmit={handleVerify} noValidate>
        <div className="otp-inputs">
          {[0, 1, 2, 3].map((index) => (
            <input
              key={index}
              ref={(element) => {
                otpBoxes.current[index] = element;
              }}
              type="text"
              inputMode="numeric"
              pattern="[0-9]*"
              maxLength={1}
              autoComplete="one-time-code"
              value={otp[index] || ''}
              aria-label={`Digit ${index + 1} of 4`}
              onChange={(event) => handleOtpChange(index, event)}
              onKeyDown={(event) => handleOtpKeyDown(index, event)}
              onPaste={handleOtpPaste}
            />
          ))}
        </div>
        <button className="submit-btn" type="submit" disabled={pending}>
          {pending ? 'Verifying…' : 'Verify Account'}
        </button>
        <button className="submit-btn secondary-btn" type="button" onClick={onBack}>
          Back
        </button>
      </form>

      <div id="otp-message">{message}</div>
      </div>
    </div>
  );
}
