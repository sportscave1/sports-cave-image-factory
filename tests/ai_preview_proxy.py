"""Loopback ingress for Docker's internal-only acceptance network; no generic proxy."""
import select
import socket
import threading

def forward(client, host, port):
    with client, socket.create_connection((host,port),timeout=5) as upstream:
        upstream.settimeout(None)
        while True:
            ready,_,_=select.select([client,upstream],[],[],60)
            for source in ready:
                data=source.recv(65536)
                if not data:return
                (upstream if source is client else client).sendall(data)

def listen(port, host, target):
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        server.bind(('0.0.0.0',port));server.listen(32)
        while True:
            client,_=server.accept()
            threading.Thread(target=forward,args=(client,host,target),daemon=True).start()

threading.Thread(target=listen,args=(5432,'ai-db',5432),daemon=True).start()
listen(8501,'sports-cave-ai-web-20261101-d2835a7c',8501)
