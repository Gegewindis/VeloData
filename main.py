import Data.Scripts.socket_logic as SL
import os
import shutil
from PySide6.QtWidgets import QApplication, QMainWindow, QFileDialog
from PySide6.QtGui import QIcon
from Data.Design.ui import Ui_MainWindow

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.ui = Ui_MainWindow()
        self.ui.setupUi(self)

        self.setWindowTitle("VeloData")
        self.setWindowIcon(QIcon("Data/Images/icon.png"))

        # Reciever
        self.recieverSocket = None
        self.recieverThread = None

        # Sender
        self.senderSocket = None
        self.senderThread = None

        # Other attributes
        self.downloaded = 0

        # Button Events
        self.ui.senderPushButton.clicked.connect(self.senderPushButton_callback)
        self.ui.recieverPushButton.clicked.connect(self.recieverPushButton_callback)
        self.ui.removePushButton.clicked.connect(self.removePushButton_callback)
        self.ui.browsePushButton.clicked.connect(self.browsePushButton_callback)
        self.ui.sendPushButton.clicked.connect(self.sendPushButton_callback)
        self.ui.connectPushButton.clicked.connect(self.connectPushButton_callback)
        self.ui.startPushButton.clicked.connect(self.startPushButton_callback)

        # Labels
        self.ui.usingIPLabel.setText(f"IP: {SL.getUserIp()}")
        self.ui.destinationLineEdit.setText("192.168.1.")
        self.ui.dropFileLabel.fileDropped.connect(self.on_dropped_file)

    # Callback methods
    def senderPushButton_callback(self):
        """Sets the window to the sender page"""
        self.ui.stackedWidget.setCurrentIndex(0)

    def recieverPushButton_callback(self):
        """Sets the window to the reciever page"""
        self.ui.stackedWidget.setCurrentIndex(1)

    def removePushButton_callback(self):
        """Removes a current selected file"""
        fileName = self.ui.removeComboBox.currentText()
        if not fileName:
            return
        self.remove_file(fileName)
        
    def browsePushButton_callback(self):
        """Select files to upload"""
        filePaths, _ = QFileDialog.getOpenFileNames(self, "Select File")
        for filePath in filePaths:
            fileName = os.path.basename(filePath)

            if self.ui.removeComboBox.findText(fileName) >= 0:
                continue

            shutil.copy(filePath, os.path.join(SL.SEND_DIR, fileName))

            self.ui.removeComboBox.addItem(fileName)
            self.ui.addedFilesPlainTextEdit.insertPlainText(fileName + "\n")

    def connectPushButton_callback(self):
        """Either tries to starts the connection process or ends the connection"""
        if self.senderSocket:
            self.disconnect_sender()
            return
        
        # Disables page switching
        self.ui.recieverPushButton.setEnabled(False)

        # Error check
        if (hostname := self.ui.destinationLineEdit.text()) == "":
            self.ui.senderInfoPlainTextEdit.setPlainText("Please fill out the 'destination' field!")
            self.ui.recieverPushButton.setEnabled(True)
            return
        if not (port := self.ui.portLineEdit.text()).isdigit():
            self.ui.senderInfoPlainTextEdit.setPlainText("Please enter a number in the 'port' field!")
            self.ui.recieverPushButton.setEnabled(True)
            return
        
        # Tries connecting
        self.set_sender_status("orange")
        self.senderSocket = SL.senderConnect(hostname, int(port))

        if self.senderSocket:
            # Update UI
            self.ui.senderInfoPlainTextEdit.setPlainText("")
            self.ui.connectPushButton.setText("Disconnect")
            self.set_sender_status("green")

        else:
            # Update UI
            self.ui.senderInfoPlainTextEdit.setPlainText("Connection failed, make sure to have the right IP address and port that the reciever uses.\n\nKeep in mind the the current version can only handle datatransfers on the same local network!")
            self.set_sender_status("red")

            # Enable page switch in case of fail
            self.ui.recieverPushButton.setEnabled(True)

    def sendPushButton_callback(self):
        """Sends the files"""
        if not self.senderSocket:
            return
        self.ui.sendPushButton.setEnabled(False)
        self.ui.removePushButton.setEnabled(False)
        self.senderThread = SL.SenderThread(self.senderSocket)
        self.senderThread.removeFile.connect(self.remove_file)
        self.senderThread.sentProgress.connect(self.set_sent_progress)
        self.senderThread.sentStatus.connect(self.on_send_failed)
        self.senderThread.finished.connect(lambda: self.ui.sendPushButton.setEnabled(True))
        self.senderThread.finished.connect(lambda: self.ui.removePushButton.setEnabled(True))
        self.senderThread.start()

    def startPushButton_callback(self):
        """Either starts the reciever or ends the reciever"""
        if self.recieverSocket:
            # Reset
            self.recieverThread.stop()
            self.recieverThread.wait()
            self.recieverThread = None
            self.recieverSocket.close()
            self.recieverSocket = None

            # UI reset
            self.set_reciever_status("red")
            self.ui.usingPortLabel.setText(f"Using Port: -")
            self.ui.startPushButton.setText("Start reciever")
            self.ui.senderPushButton.setEnabled(True)
            return
        
        # Disable page switching
        self.ui.senderPushButton.setEnabled(False)

        # Setup
        self.recieverSocket, recieverPort = SL.setUpReciever()

        # Update UI
        self.ui.usingPortLabel.setText(f"Using Port: {str(recieverPort)}")
        self.set_reciever_status("orange")
        self.ui.startPushButton.setText("Stop reciever")

        # Reciever thread
        self.recieverThread = SL.RecieverThread(self.recieverSocket)
        self.recieverThread.statusFunc.connect(self.set_reciever_status)
        self.recieverThread.downloadFunc.connect(self.set_downloaded)
        self.recieverThread.start()

    def disconnect_sender(self):
        """Stops the sender thread and closes the connection"""
        if self.senderThread:
            self.senderThread.stop()
            self.senderThread.wait()
            self.senderThread = None
        if self.senderSocket:
            self.senderSocket.close()
            self.senderSocket = None

        self.set_sender_status("red")
        self.ui.connectPushButton.setText("Connect")
        self.ui.recieverPushButton.setEnabled(True)
        self.ui.sendPushButton.setEnabled(True)
        self.ui.removePushButton.setEnabled(True)

    def on_send_failed(self, color: str):
        """Drops the broken connection after a failed send"""
        self.disconnect_sender()
        self.set_sender_status(color)

    # UI update methods
    def set_reciever_status(self, color: str) -> None:
        """Changes the reciever signal color"""
        self.ui.StartStatusContainer.setStyleSheet("QWidget {\nbackground-color: " + color + ";\nborder-radius: 7px\n}")

    def set_sender_status(self, color: str) -> None:
        """Changes the sender signal color"""
        self.ui.connectionStatusContainer.setStyleSheet("QWidget {\nbackground-color:" + color + ";\nborder-radius: 7px\n}")
    
    def set_sent_progress(self, progress: str) -> None:
        """Sets the sender progress text"""
        self.ui.percentCompletedLabel.setText(progress)

    def set_downloaded(self, amount: int):
        """Sets the downloaded amount text"""
        self.downloaded += amount          # total in bytes
        self.ui.downloadedLabel.setText(f"Received: {self.formatSize(self.downloaded)}")

    @staticmethod
    def formatSize(n: float) -> str:
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1000:
                return f"{n:.0f} {unit}" if unit == "B" else f"{n:.2f} {unit}"
            n /= 1000
        return f"{n:.2f} TB"

    def remove_file(self, fileName: str) -> None:
        """Removes a specific file from sending folder"""
        # Removes it from the folder
        filePath = os.path.join(SL.SEND_DIR, fileName)
        os.remove(filePath)

        # Removes the selected comboBox alternative
        self.ui.removeComboBox.removeItem(self.ui.removeComboBox.findText(fileName))

        # Removes the file from the plainTextEdit
        plainText = self.ui.addedFilesPlainTextEdit.toPlainText()
        plainText = plainText.split("\n")
        plainText.remove(fileName)
        plainText = "\n".join(plainText)
        self.ui.addedFilesPlainTextEdit.setPlainText(plainText)

    def on_dropped_file(self, fileName: str) -> None:
        """Adds a file to the ui"""
        self.ui.removeComboBox.addItem(fileName)
        self.ui.addedFilesPlainTextEdit.insertPlainText(fileName + "\n")

    # Cleanup method
    def closeEvent(self, event):
        """Method for cleanup before exiting"""
        self.disconnect_sender()

        if self.recieverThread:
            self.recieverThread.stop()
            self.recieverThread.wait()
        if self.recieverSocket:
            self.recieverSocket.close()

        for fileName in os.listdir(SL.SEND_DIR):
            if fileName != ".gitkeep":
                os.remove(os.path.join(SL.SEND_DIR, fileName))

        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication()
    window = MainWindow()
    window.show()
    app.exec()