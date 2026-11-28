"""遠端模式用：把 SSH 通道送進來的筆電鏡頭（127.0.0.1:14747）轉到 0.0.0.0:14748，
讓 Docker 容器能透過 host.docker.internal 讀到。本機模式（USB 攝影機）用不到。"""
import asyncio

SRC = ("127.0.0.1", 14747)
LISTEN = ("0.0.0.0", 14748)


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    finally:
        writer.close()


async def handle(client_reader, client_writer):
    try:
        up_reader, up_writer = await asyncio.open_connection(*SRC)
    except OSError:
        client_writer.close()
        return
    await asyncio.gather(
        pipe(client_reader, up_writer), pipe(up_reader, client_writer), return_exceptions=True
    )


async def main():
    server = await asyncio.start_server(handle, *LISTEN)
    async with server:
        await server.serve_forever()


asyncio.run(main())
