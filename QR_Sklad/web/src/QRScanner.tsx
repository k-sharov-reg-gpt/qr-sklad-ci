import { useEffect, useRef, useState } from "react";

type DetectedCode = { rawValue: string };
type QRDetector = { detect: (source: HTMLVideoElement) => Promise<DetectedCode[]> };
type QRDetectorConstructor = new (options: { formats: string[] }) => QRDetector;

interface Props {
  onDetected: (value: string) => void;
  onClose: () => void;
}

export default function QRScanner({ onDetected, onClose }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const onDetectedRef = useRef(onDetected);
  const [message, setMessage] = useState("Запрашиваем доступ к камере…");
  const [manualValue, setManualValue] = useState("");
  const [cameraReady, setCameraReady] = useState(false);

  useEffect(() => { onDetectedRef.current = onDetected; }, [onDetected]);

  useEffect(() => {
    let stream: MediaStream | null = null;
    let intervalId = 0;
    let detecting = false;
    let stopped = false;

    async function start() {
      const Detector = (window as unknown as { BarcodeDetector?: QRDetectorConstructor }).BarcodeDetector;
      if (!Detector) {
        setMessage("Автоматическое распознавание QR не поддерживается этим браузером. Введите код вручную или откройте приложение в Chrome/Edge.");
        return;
      }
      if (!navigator.mediaDevices?.getUserMedia) {
        setMessage("Камера недоступна. Для сканирования нужен HTTPS и разрешение на использование камеры.");
        return;
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } }
        });
        if (stopped) { stream.getTracks().forEach((track) => track.stop()); return; }
        const video = videoRef.current;
        if (!video) return;
        video.srcObject = stream;
        await video.play();
        const detector = new Detector({ formats: ["qr_code"] });
        setCameraReady(true);
        setMessage("Наведите камеру на QR-код.");
        intervalId = window.setInterval(async () => {
          if (detecting || stopped || !video.videoWidth) return;
          detecting = true;
          try {
            const codes = await detector.detect(video);
            const value = codes[0]?.rawValue?.trim();
            if (value) {
              stopped = true;
              onDetectedRef.current(value);
            }
          } catch {
            setMessage("Не удалось распознать изображение. Попробуйте удерживать код в центре кадра.");
          } finally {
            detecting = false;
          }
        }, 300);
      } catch (error) {
        const name = error instanceof DOMException ? error.name : "";
        setMessage(name === "NotAllowedError"
          ? "Доступ к камере запрещён. Разрешите камеру в настройках браузера или введите код вручную."
          : "Не удалось открыть камеру. Проверьте разрешения браузера или введите код вручную.");
      }
    }

    void start();
    return () => {
      stopped = true;
      if (intervalId) window.clearInterval(intervalId);
      stream?.getTracks().forEach((track) => track.stop());
      const video = videoRef.current;
      if (video) video.srcObject = null;
    };
  }, []);

  return (
    <div className="qr-modal-backdrop" role="presentation" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose();
    }}>
      <section className="qr-modal" role="dialog" aria-modal="true" aria-labelledby="qr-title">
        <div className="qr-modal-heading">
          <div><p className="eyebrow">БЫСТРЫЙ ПОИСК</p><h2 id="qr-title">Сканирование QR-кода</h2></div>
          <button className="quiet-button" type="button" onClick={onClose} aria-label="Закрыть сканер">Закрыть</button>
        </div>
        <video ref={videoRef} className={cameraReady ? "qr-video ready" : "qr-video"} muted playsInline aria-label="Изображение с камеры" />
        <p className="qr-status" role="status">{message}</p>
        <form className="qr-manual-form" onSubmit={(event) => {
          event.preventDefault();
          const value = manualValue.trim();
          if (value) onDetectedRef.current(value);
        }}>
          <label>Или введите код вручную
            <input autoFocus value={manualValue} onChange={(event) => setManualValue(event.target.value)} placeholder="Код товара или QR-содержимое" maxLength={512} />
          </label>
          <button className="primary-button" type="submit" disabled={!manualValue.trim()}>Найти код</button>
        </form>
        <p className="footnote">Поиск выполняется среди уже загруженных строк остатков. Это не создаёт складских операций.</p>
      </section>
    </div>
  );
}
