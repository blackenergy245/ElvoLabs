from langchain_huggingface.embeddings import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import PyMuPDFLoader
from langchain_community.vectorstores import Chroma
from dotenv import load_dotenv

load_dotenv()
embed = HuggingFaceEmbeddings(model_name = "sentence-transformers/all-MiniLM-L6-v2")

inp = int(input("Enter the number of research papers u want to add: "))
docs =[]
for i in range(inp):
    doc = input("Enter the file name: ")
    read = PyMuPDFLoader(doc).load()
    docs.extend(read)

splitter = RecursiveCharacterTextSplitter(
    chunk_size = 850,
    chunk_overlap = 120
)
chunks = splitter.split_documents(docs)
db = Chroma.from_documents(
    documents=chunks,
    embedding=embed,
    persist_directory="ResearchDB"
)