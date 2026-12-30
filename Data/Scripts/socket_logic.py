from socket import (
    socket, 
    AF_INET, 
    SOCK_STREAM,
    gethostbyname,
    gethostname,
    create_connection
    )
from Crypto.Cipher import AES
import os
from PySide6.QtCore import QThread, Signal
import shutil
import re
from pathlib import Path

KEY = b"VeloDataTestKey1"
CHUNK_SIZE = 65536 # 64kb

# RECIEVED_DIR = "Recieved_files/"
SEND_DIR = "Sending_files/"
RECIEVED_DIR = str(Path.home() / "Downloads")

_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL",
             *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}

def setUpReciever() -> tuple[socket, int]:
    serverSocket = socket(AF_INET, SOCK_STREAM)
    serverSocket.bind(('', 0))
    port = serverSocket.getsockname()[1]
    serverSocket.listen()
    return (serverSocket, port)

def getUserIp() -> str:
    return gethostbyname(gethostname())

def senderConnect(hostName: str, port: int) -> socket | None:
    try:
        return create_connection((hostName, port), timeout=5)
    except (OSError, ValueError, OverflowError) as e:
        print(e)
        return None

def uniquePath(folder: str, fileName: str) -> str:
    """Returns a path that doesn't overwrite an existing file"""
    original = Path(folder) / fileName
    path = original
    n = 1
    while path.exists():
        path = original.with_name(f"{original.stem} ({n}){original.suffix}")
        n += 1
    return str(path)

class RecieverThread(QThread):
    statusFunc = Signal(str)
    downloadFunc = Signal(object)
    
    def __init__(self, serverSocket: socket):
        super().__init__()
        self.running = True
        self.serverSocket = serverSocket
        self.serverSocket.settimeout(1.0)

    def run(self):
        """Wait for clients and serve them one at a time."""
        while self.running:
            try:
                client, _ = self.serverSocket.accept()
            except TimeoutError:
                continue        # nobody yet, check self.running again
            except OSError:
                break           # server socket was closed

            with client:        # always closes the client, however we leave
                client.settimeout(1.0)
                self.statusFunc.emit("green")
                self._serve(client)

    def stop(self) -> None:
        self.running = False

    def _serve(self, client: socket):
        """Receive files until stopped or the connection fails."""
        while self.running:
            try:
                size = self._recieveFile(client)
            except InterruptedError:    # stop() was called
                return
            except Exception as e:
                print(e)                # later: self.errorOccurred.emit(str(e))
                self.statusFunc.emit("orange")
                return
            self.downloadFunc.emit(size)

    def _validateName(self, name: str) -> None:
        if _FORBIDDEN.search(name):
            raise ValueError("Forbidden character in file name")
        if name in (".", ".."):
            raise ValueError("Bad file name")
        if name != name.rstrip(" ."):
            raise ValueError("File name ends with a dot or space")
        if name.split(".")[0].upper() in _RESERVED:
            raise ValueError("Reserved file name")

    def _recieve(self, sock: socket, size: int) -> bytes:
        data = bytearray()
        while len(data) < size:
            if not self.running:
                raise InterruptedError
            try:
                chunk = sock.recv(min(size - len(data), CHUNK_SIZE))
            except TimeoutError:
                continue 

            if not chunk:
                raise ConnectionError("Peer closed connection")
            
            data.extend(chunk)
        return bytes(data)

    def _recieveHeader(self, sock: socket) -> tuple[str, int]:
        nameSize = int.from_bytes(self._recieve(sock, 1), "big")
        fileName = self._recieve(sock, nameSize).decode()
        fileSize = int.from_bytes(self._recieve(sock, 6), "big")

        if fileSize > shutil.disk_usage(RECIEVED_DIR).free:
            raise ValueError("Not enough disk space")

        if nameSize <= 0:
            raise ValueError("Bad name length")

        self._validateName(fileName)
        
        return (fileName, fileSize)

    def _recieveFile(self, sock: socket) -> int:
        fileName, fileSize = self._recieveHeader(sock)
        header = len(fileName.encode()).to_bytes(1, "big") + fileName.encode() + fileSize.to_bytes(6, "big")

        nonce = self._recieve(sock, 16)
        cypher = AES.new(KEY, AES.MODE_EAX, nonce=nonce)
        cypher.update(header)

        finalPath = uniquePath(RECIEVED_DIR, fileName)
        tempPath = finalPath + ".part"

        try:
            with open(tempPath, "wb") as fh:
                remaining = fileSize
                while remaining > 0:
                    data = self._recieve(sock, min(CHUNK_SIZE, remaining))
                    fh.write(cypher.decrypt(data))
                    remaining -= len(data)
            tag = self._recieve(sock, 16)
            cypher.verify(tag)
            os.replace(tempPath, finalPath)
        except BaseException:
            try:
                os.remove(tempPath)
            except OSError:
                pass
            raise

        sock.sendall(b"\x01")
        return fileSize


class SenderThread(QThread):
    sentStatus = Signal(str)
    sentProgress = Signal(str)
    removeFile = Signal(str)

    def __init__(self, client: socket):
        super().__init__()
        self.client = client
        self.client.settimeout(10.0)    # don't block forever
        self.running = True

    def run(self):
        try:
            fileNames = [
                name for name in os.listdir(SEND_DIR)
                if name != ".gitkeep" and os.path.isfile(os.path.join(SEND_DIR, name))
            ]
            self.sentProgress.emit(f"0/{len(fileNames)}")

            for count, fileName in enumerate(fileNames, start=1):
                self._sendFile(fileName)
                self.removeFile.emit(fileName)
                self.sentProgress.emit(f"{count}/{len(fileNames)}")
        except InterruptedError:        # stop() was called
            pass
        except OSError as e:            # network or file error
            print(e)
            self.sentStatus.emit("orange")

    def _sendFile(self, fileName: str) -> None:
        filePath = os.path.join(SEND_DIR, fileName)
        fileSize = os.path.getsize(filePath)
        nameBytes = fileName.encode()
        header = len(nameBytes).to_bytes(1, "big") + nameBytes + fileSize.to_bytes(6, "big")

        cypher = AES.new(KEY, AES.MODE_EAX)
        cypher.update(header)
        self.client.sendall(header + cypher.nonce)

        with open(filePath, "rb") as fh:
            while data := fh.read(CHUNK_SIZE):
                if not self.running:
                    raise InterruptedError
                self.client.sendall(cypher.encrypt(data))

        self.client.sendall(cypher.digest())

        if self.client.recv(1) != b"\x01":
            raise ConnectionError("Receiver did not confirm the file")

    def stop(self) -> None:
        self.running = False