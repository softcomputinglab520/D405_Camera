# D405_Camera
## Intel RealSense D405 Camera Streaming Toolkit
A lightweight, Python-based solution designed for the Intel RealSense D405 camera. This toolkit facilitates capturing video streams, encoding them via FFmpeg, and pushing them to a specified streaming server or local viewer. It is well-suited for deployment in distributed vision systems, multi-node clusters, or edge computing environments.

### 📂 Repository Structure
+ ```ffmpeg_sender.py```: Initializes the D405 camera, captures the video frames, and pipes them to an FFmpeg process for encoding and streaming.

+ ```local_viewer.py```: A local client to receive and display the incoming video stream, primarily used for real-time monitoring and debugging.

+ ```config.json```: The central configuration file for managing camera resolution, frame rates (FPS), FFmpeg encoding parameters, and stream destination URLs.

+ ```requirements.txt```: Python package dependencies.

### ⚠️ D405 Hardware Specifics
When modifying the underlying camera capture logic, please observe the following hardware-specific constraints for the D405:

+ RGB Data Capture: The D405 strictly requires the use of rs.stream.color to retrieve RGB frame data.

+ No Stream Indexing: Unlike other models in the RealSense lineup, the D405 does not support stream indexing. Ensure that stream index parameters are omitted during pipeline configuration to prevent initialization failures.

### ⚙️ Prerequisites & Installation
1. System Dependencies: Ensure that ffmpeg is installed on your operating system and properly added to your system's PATH.

2. Python Environment: Install the required Python packages (it is recommended to use a virtual environment):

```Bash
pip install -r requirements.txt
```

### 🚀 Usage
1. Configuration<br>
Update the config.json file to match your network architecture and hardware requirements (e.g., target IP, port, and streaming protocol).

2. Start the Video Stream (Sender Node)<br>
Run the sender script on the machine directly connected to the D405 camera (e.g., a worker node handling the hardware integration):

```Bash
python ffmpeg_sender.py
```

3. Monitor the Stream (Viewer Node)<br>
On the receiving machine (e.g., a master node) or in a new terminal window on the same device, launch the viewer to confirm the stream is active:

```Bash
python local_viewer.py
```
